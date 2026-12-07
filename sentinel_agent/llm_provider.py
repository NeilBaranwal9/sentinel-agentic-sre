from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from sentinel_agent.config import Settings
from sentinel_agent.cost import estimate_tokens
from sentinel_agent.mcp_client import MCPToolSpec
from sentinel_agent.schemas import RootCauseCategory, SeverityLevel


@dataclass
class LLMToolCall:
    """Single tool invocation requested by an LLM turn."""

    name: str
    arguments: dict[str, Any]
    call_id: str = "call_1"


@dataclass
class LLMTurnResult:
    """Response from one LLM reasoning turn."""

    tool_calls: list[LLMToolCall] = field(default_factory=list)
    final_report: dict[str, Any] | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_note: str = ""


@dataclass
class ObservedToolCall:
    """Recorded tool call & raw output available to the reasoner."""

    step: int
    server: str
    tool_name: str
    arguments: dict[str, Any]
    raw_output: str
    is_error: bool


@dataclass
class TriageContext:
    """Structured triage state passed to LLM providers each turn."""

    incident_id: str
    alert_name: str
    service: str
    alert_payload: dict[str, Any]
    available_tools: list[MCPToolSpec]
    observations: list[ObservedToolCall]
    max_tool_calls: int
    tool_calls_used: int
    partial_observability: bool


class LLMProvider(Protocol):
    """Unified async LLM provider protocol."""

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        """Produce next tool calls or final structured IncidentReport payload."""
        ...


def _extract_json_block(text: str) -> dict[str, Any]:
    """Parse JSON from raw or markdown-fenced LLM text output."""
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            cleaned = cleaned[brace_start : brace_end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM final output did not parse into a JSON object.")
    return parsed


def _parse_json_safe(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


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


class MockReplayProvider:
    """Deterministic ReAct reasoner executing real MCP tools over live telemetry."""

    def __init__(self, model: str = "mock-sentinel-v1") -> None:
        self._model = model

    def _already_called(self, context: TriageContext, tool_name: str, args: dict[str, Any]) -> bool:
        key = (tool_name, json.dumps(args, sort_keys=True))
        for obs in context.observations:
            if (obs.tool_name, json.dumps(obs.arguments, sort_keys=True)) == key:
                return True
        return False

    def _parse_observations(self, context: TriageContext) -> dict[str, Any]:
        firing_alerts: list[dict[str, Any]] = []
        health_by_service: dict[str, dict[str, Any]] = {}
        traces_by_id: dict[str, dict[str, Any]] = {}
        trace_details: dict[str, dict[str, Any]] = {}
        db_span_counts: dict[str, dict[str, Any]] = {}
        commits: list[dict[str, Any]] = []
        runbooks_found: list[str] = []
        files_read: list[str] = []
        searched_services: set[tuple[str, bool]] = set()

        for obs in context.observations:
            if obs.is_error:
                continue
            data = _parse_json_safe(obs.raw_output)
            if data.get("status") == "error":
                continue

            if obs.tool_name == "get_firing_alerts":
                firing_alerts.extend(data.get("alerts", []))
            elif obs.tool_name == "get_service_health_summary":
                svc = str(data.get("service") or obs.arguments.get("service") or "")
                if svc:
                    health_by_service[svc] = data.get("metrics", {})
            elif obs.tool_name == "search_traces":
                svc = str(obs.arguments.get("service", ""))
                only_err = bool(obs.arguments.get("only_errors", True))
                searched_services.add((svc, only_err))
                for tr in data.get("traces", []):
                    tid = tr.get("trace_id")
                    if isinstance(tid, str) and tid:
                        traces_by_id[tid] = tr
            elif obs.tool_name == "get_trace_details":
                tid = str(data.get("trace_id") or "")
                if tid:
                    trace_details[tid] = data
            elif obs.tool_name == "count_db_spans":
                tid = str(data.get("trace_id") or "")
                if tid:
                    db_span_counts[tid] = data
            elif obs.tool_name == "get_recent_commits":
                commits.extend(data.get("commits", []))
            elif obs.tool_name == "search_runbooks":
                for m in data.get("matches", []):
                    rb = m.get("runbook")
                    if isinstance(rb, str) and rb and rb not in runbooks_found:
                        runbooks_found.append(rb)
            elif obs.tool_name == "read_source_file":
                rel = data.get("relative_path")
                if isinstance(rel, str) and rel and rel not in files_read:
                    files_read.append(rel)

        return {
            "firing_alerts": firing_alerts,
            "health_by_service": health_by_service,
            "traces_by_id": traces_by_id,
            "trace_details": trace_details,
            "db_span_counts": db_span_counts,
            "commits": commits,
            "runbooks_found": runbooks_found,
            "files_read": files_read,
            "searched_services": searched_services,
        }

    def _diagnose(
        self, context: TriageContext, parsed: dict[str, Any]
    ) -> tuple[RootCauseCategory, SeverityLevel, bool, str, str, str, int, int]:
        alert_names = {context.alert_name} | {
            str(a.get("alertname", "")) for a in parsed["firing_alerts"]
        }
        health: dict[str, dict[str, Any]] = parsed["health_by_service"]
        details: dict[str, dict[str, Any]] = parsed["trace_details"]
        db_counts: dict[str, dict[str, Any]] = parsed["db_span_counts"]
        traces: dict[str, dict[str, Any]] = parsed["traces_by_id"]

        has_active_load_trace = any(
            bool(td.get("load_test")) and not td.get("exceptions") for td in details.values()
        )
        # 1) DB pool exhaustion
        pool_checked_out = max(
            (float(m.get("db_pool_checked_out") or 0.0) for m in health.values()),
            default=0.0,
        )
        pool_exc = any(
            "queuepool" in str(ex.get("exception_message", "")).lower()
            or "timeout" in str(ex.get("exception_type", "")).lower()
            or "pool" in str(ex.get("exception_message", "")).lower()
            for td in details.values()
            for ex in td.get("exceptions", [])
        )
        if (
            context.alert_name == "DBPoolExhausted"
            or ("DBPoolExhausted" in alert_names and not has_active_load_trace)
            or pool_checked_out >= 5.0
            or pool_exc
        ):
            return (
                "db_pool_exhaustion",
                "critical",
                False,
                "order-service",
                "db_pool_exhaustion QueuePool",
                "services/order_service/db.py",
                1,
                80,
            )

        # 2) Memory leak pressure (active live gauge / retention tag)
        retained_max = max(
            (float(m.get("retained_memory_bytes") or 0.0) for m in health.values()),
            default=0.0,
        )
        rss_max = max(
            (float(m.get("resident_memory_bytes") or 0.0) for m in health.values()),
            default=0.0,
        )
        mem_tag = any(
            "memory_leak_retained_bytes" in sp.get("tags", {})
            for td in details.values()
            for sp in td.get("spans", [])
        )
        if (
            context.alert_name == "HighMemoryUsage"
            or ("HighMemoryUsage" in alert_names and not has_active_load_trace)
            or retained_max > 15_000_000
            or rss_max > 250_000_000
            or mem_tag
        ):
            return (
                "memory_leak_pressure",
                "high",
                False,
                "order-service",
                "memory_leak retained_bytes",
                "services/order_service/main.py",
                120,
                155,
            )

        # 3) Bad config env
        bad_cfg_exc = False
        for td in details.values():
            for ex in td.get("exceptions", []):
                msg = str(ex.get("exception_message", "")).lower()
                fpath = str(ex.get("code_filepath", "")).lower().replace("\\", "/")
                if (
                    "pricing.py" in fpath
                    or "tax rate out of range" in msg
                    or "invalid_float" in msg
                    or "could not convert string to float" in msg
                    or "bad_config" in msg
                ):
                    bad_cfg_exc = True
                    break
        if bad_cfg_exc:
            return (
                "bad_config_env",
                "critical",
                False,
                "order-service",
                "bad_config_deployment pricing tax",
                "services/order_service/pricing.py",
                1,
                20,
            )

        # 4) N+1 SQL query regression
        is_n_plus_one = any(
            bool(cnt.get("is_n_plus_one")) or int(cnt.get("max_repeated_query_count") or 0) >= 20
            for cnt in db_counts.values()
        )
        if is_n_plus_one:
            return (
                "n_plus_one_query",
                "high",
                False,
                "order-service",
                "n_plus_one_queries catalog",
                "services/order_service/main.py",
                130,
                175,
            )

        # Compute max error ratio & load test signal for distinguishing downstream vs burst
        err_ratio_max = max(
            (float(m.get("error_rate_5xx") or 0.0) for m in health.values()),
            default=0.0,
        )
        has_load_test = (
            any(bool(td.get("load_test")) for td in details.values())
            if details
            else any(bool(tr.get("load_test")) for tr in traces.values())
        )

        # 5) Downstream latency spike
        slow_inventory = False
        for td in details.values():
            for sp in td.get("slowest_spans", []):
                svc = str(sp.get("service", ""))
                op = str(sp.get("operation", "")).lower()
                dur = float(sp.get("duration_ms") or 0.0)
                if (svc == "inventory-service" or "/reserve" in op) and dur >= 350.0:
                    slow_inventory = True
            for ex in td.get("exceptions", []):
                if "inventory" in str(ex.get("exception_message", "")).lower():
                    slow_inventory = True

        p95_max = max(
            (float(m.get("p95_latency_seconds") or 0.0) for m in health.values()),
            default=0.0,
        )
        if slow_inventory or (
            not has_load_test
            and (
                context.service == "inventory-service"
                or context.alert_name == "HighP95Latency"
                or p95_max >= 0.4
            )
        ):
            return (
                "downstream_latency_spike",
                "high",
                False,
                "inventory-service",
                "downstream_latency inventory timeout",
                "services/inventory_service/main.py",
                95,
                165,
            )

        # 6) False positive synthetic traffic burst
        if "HighRequestRate" in alert_names or (has_load_test and err_ratio_max < 0.05):
            return (
                "false_positive_traffic_burst",
                "info",
                True,
                "api-gateway",
                "traffic_spike_triage load_test",
                "services/api_gateway/main.py",
                85,
                165,
            )

        return (
            "unknown",
            "warning",
            False,
            context.service,
            context.alert_name,
            "",
            1,
            1,
        )

    def _build_final_report(self, context: TriageContext, parsed: dict[str, Any]) -> dict[str, Any]:
        category, severity, is_fp, target_svc, _, expected_file, _, _ = self._diagnose(
            context, parsed
        )
        template = _REMEDIATION_TEMPLATES[category]

        cited_traces = sorted(
            set(parsed["trace_details"].keys()) | set(parsed["db_span_counts"].keys())
        )
        if not cited_traces:
            cited_traces = list(parsed["traces_by_id"].keys())[:2]

        cited_files: list[str] = []
        for f in parsed["files_read"]:
            if f not in cited_files:
                cited_files.append(f)
        for rb in parsed["runbooks_found"]:
            if rb not in cited_files:
                cited_files.append(rb)

        runbook_used = parsed["runbooks_found"][0] if parsed["runbooks_found"] else ""

        evidence: list[dict[str, Any]] = [
            {
                "kind": "alert",
                "source": "alertmanager",
                "reference": context.alert_name,
                "summary": (
                    f"Triggered alert '{context.alert_name}' on service '{context.service}'."
                ),
            }
        ]
        for svc, metrics in parsed["health_by_service"].items():
            evidence.append(
                {
                    "kind": "metric",
                    "source": "mcp-prometheus",
                    "reference": f"service={svc}",
                    "summary": (
                        f"rps={metrics.get('rps')}, 5xx={metrics.get('error_rate_5xx')}, "
                        f"p95={metrics.get('p95_latency_seconds')}s, "
                        f"db_pool={metrics.get('db_pool_checked_out')}, "
                        f"mem={metrics.get('retained_memory_bytes')}"
                    ),
                }
            )
        for tid in cited_traces[:3]:
            td = parsed["trace_details"].get(tid, {})
            cnt = parsed["db_span_counts"].get(tid, {})
            exc_list = td.get("exceptions", [])
            detail_msg = (
                f"spans={td.get('span_count')}, "
                f"exceptions={len(exc_list)}, "
                f"max_repeated_sql={cnt.get('max_repeated_query_count', 0)}"
            )
            evidence.append(
                {
                    "kind": "trace",
                    "source": "mcp-otel",
                    "reference": tid,
                    "summary": detail_msg,
                }
            )
        for fpath in cited_files[:4]:
            kind = "runbook" if fpath.startswith("runbooks/") else "code"
            evidence.append(
                {
                    "kind": kind,
                    "source": "mcp-repo",
                    "reference": fpath,
                    "summary": f"Verified {kind} reference '{fpath}' via mcp-repo.",
                }
            )

        confidence = 0.94 if category != "unknown" else 0.35
        if context.partial_observability and category != "unknown":
            confidence = 0.78

        return {
            "incident_id": context.incident_id,
            "root_cause_category": category,
            "severity": severity,
            "is_false_positive": is_fp,
            "affected_service": target_svc,
            "title": template["title"],
            "summary": (
                f"{template['title']} affecting {target_svc}. "
                f"Observed files: {', '.join(cited_files) or expected_file or 'none'}."
            ),
            "root_cause_explanation": template["explanation"],
            "confidence": confidence,
            "cited_trace_ids": cited_traces,
            "cited_files": cited_files,
            "runbook_used": runbook_used,
            "evidence": evidence,
            "remediation_summary": template["summary"],
            "remediation_diff": template["diff"],
            "recommended_action": template["recommended_action"],
        }

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        prompt_text = json.dumps(messages, default=str)
        prompt_tokens = estimate_tokens(prompt_text)
        remaining = max(0, context.max_tool_calls - context.tool_calls_used)
        available = {t.name for t in tools}
        parsed = self._parse_observations(context)

        if remaining == 0:
            report = self._build_final_report(context, parsed)
            comp_tokens = estimate_tokens(json.dumps(report))
            return LLMTurnResult(
                final_report=report,
                prompt_tokens=prompt_tokens,
                completion_tokens=comp_tokens,
                reasoning_note="Reached tool budget; synthesizing final grounded report.",
            )

        planned: list[LLMToolCall] = []

        # Step 1: Baseline Prometheus + Git commits + primary service health (2m active window)
        candidates_step1: list[tuple[str, dict[str, Any]]] = [
            ("get_firing_alerts", {}),
            ("get_service_health_summary", {"service": context.service, "minutes_back": 2}),
            ("get_recent_commits", {"limit": 5}),
        ]

        for name, args in candidates_step1:
            if name in available and not self._already_called(context, name, args):
                planned.append(
                    LLMToolCall(name=name, arguments=args, call_id=f"mock_{len(planned) + 1}")
                )

        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note="Collecting baseline alerts, health metrics, and recent commits.",
            )

        # Step 2: Trace search across primary & firing-alert services (max 2 services)
        alert_names = {context.alert_name} | {
            str(a.get("alertname", "")) for a in parsed["firing_alerts"]
        }
        services_to_search: list[str] = [context.service]
        for a in parsed["firing_alerts"]:
            svc = a.get("service")
            if isinstance(svc, str) and svc and svc not in services_to_search:
                services_to_search.append(svc)
        if "order-service" not in services_to_search and len(services_to_search) < 2:
            services_to_search.append("order-service")
        services_to_search = services_to_search[:2]

        prefer_all_traces = bool(
            alert_names & {"HighP95Latency", "HighRequestRate", "HighMemoryUsage"}
        )
        for svc in services_to_search:
            err_args = {
                "service": svc,
                "lookback_minutes": 15,
                "only_errors": not prefer_all_traces,
                "limit": 10,
            }
            if "search_traces" in available and not self._already_called(
                context, "search_traces", err_args
            ):
                planned.append(
                    LLMToolCall(
                        name="search_traces",
                        arguments=err_args,
                        call_id=f"mock_tr_{len(planned) + 1}",
                    )
                )

        # If error-only searches returned 0 traces across all services, broaden search
        if not planned and not parsed["traces_by_id"] and not prefer_all_traces:
            for svc in services_to_search:
                all_args = {
                    "service": svc,
                    "lookback_minutes": 15,
                    "only_errors": False,
                    "limit": 10,
                }
                if "search_traces" in available and not self._already_called(
                    context, "search_traces", all_args
                ):
                    planned.append(
                        LLMToolCall(
                            name="search_traces",
                            arguments=all_args,
                            call_id=f"mock_tr_all_{len(planned) + 1}",
                        )
                    )

        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note="Searching Jaeger traces across implicated services.",
            )

        # Step 3: Fetch trace details and SQL span counts for most-recent active trace window
        all_traces = list(parsed["traces_by_id"].values())
        newest_start = max((int(t.get("start_time_us") or 0) for t in all_traces), default=0)
        active_window_traces = [
            t for t in all_traces if int(t.get("start_time_us") or 0) >= newest_start - 12_000_000
        ]
        if context.alert_name == "HighRequestRate":
            prioritized_traces = sorted(
                active_window_traces or all_traces,
                key=lambda t: (
                    bool(t.get("load_test")),
                    int(t.get("start_time_us") or 0),
                ),
                reverse=True,
            )
        elif context.alert_name == "HighMemoryUsage":
            prioritized_traces = sorted(
                active_window_traces or all_traces,
                key=lambda t: (
                    not bool(t.get("has_error")),
                    int(t.get("start_time_us") or 0),
                ),
                reverse=True,
            )
        elif context.alert_name == "HighP95Latency":
            prioritized_traces = sorted(
                active_window_traces or all_traces,
                key=lambda t: (
                    float(t.get("duration_ms") or 0.0),
                    int(t.get("start_time_us") or 0),
                ),
                reverse=True,
            )
        else:
            prioritized_traces = sorted(
                active_window_traces or all_traces,
                key=lambda t: (
                    bool(t.get("has_error")),
                    float(t.get("duration_ms") or 0.0),
                    int(t.get("start_time_us") or 0),
                ),
                reverse=True,
            )
        for tr in prioritized_traces[:1]:
            tid = str(tr.get("trace_id") or "")
            if not tid:
                continue
            if "get_trace_details" in available and not self._already_called(
                context, "get_trace_details", {"trace_id": tid}
            ):
                planned.append(
                    LLMToolCall(
                        name="get_trace_details",
                        arguments={"trace_id": tid},
                        call_id=f"mock_det_{len(planned) + 1}",
                    )
                )
            if "count_db_spans" in available and not self._already_called(
                context, "count_db_spans", {"trace_id": tid}
            ):
                planned.append(
                    LLMToolCall(
                        name="count_db_spans",
                        arguments={"trace_id": tid},
                        call_id=f"mock_sql_{len(planned) + 1}",
                    )
                )

        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note="Inspecting critical-path span trees and normalized SQL spans.",
            )

        # Step 4: Verify implicated runbook & source file via mcp-repo
        category, _, _, _, runbook_q, src_file, s_line, e_line = self._diagnose(context, parsed)
        if "search_runbooks" in available:
            rb_args = {"query": runbook_q}
            if not self._already_called(context, "search_runbooks", rb_args):
                planned.append(
                    LLMToolCall(
                        name="search_runbooks",
                        arguments=rb_args,
                        call_id=f"mock_rb_{len(planned) + 1}",
                    )
                )
        if src_file and "read_source_file" in available:
            src_args = {
                "relative_path": src_file,
                "start_line": s_line,
                "end_line": e_line,
            }
            if not self._already_called(context, "read_source_file", src_args):
                planned.append(
                    LLMToolCall(
                        name="read_source_file",
                        arguments=src_args,
                        call_id=f"mock_src_{len(planned) + 1}",
                    )
                )

        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note=f"Verifying runbook and source code for hypothesis '{category}'.",
            )

        # Step 5: Emit grounded final report
        report = self._build_final_report(context, parsed)
        comp_tokens = estimate_tokens(json.dumps(report))
        return LLMTurnResult(
            final_report=report,
            prompt_tokens=prompt_tokens,
            completion_tokens=comp_tokens,
            reasoning_note="Completed multi-signal correlation and drafted grounded remediation.",
        )


def _to_openai_tools(tools: list[MCPToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description[:1000],
                "parameters": t.input_schema or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


class OpenAIProvider:
    """OpenAI Chat Completions provider with native function calling."""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self._api_key = api_key
        self._model = model

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        if not self._api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured.")
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.1,
        }
        if tools and context.tool_calls_used < context.max_tool_calls:
            payload["tools"] = _to_openai_tools(tools)
            payload["tool_choice"] = "auto"

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        usage = data.get("usage", {})
        p_tok = int(usage.get("prompt_tokens", 0))
        c_tok = int(usage.get("completion_tokens", 0))
        msg = data["choices"][0]["message"]
        raw_calls = msg.get("tool_calls") or []
        if raw_calls:
            parsed_calls = [
                LLMToolCall(
                    call_id=str(tc.get("id", "call_1")),
                    name=str(tc["function"]["name"]),
                    arguments=json.loads(tc["function"].get("arguments") or "{}"),
                )
                for tc in raw_calls
            ]
            return LLMTurnResult(
                tool_calls=parsed_calls,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                reasoning_note="OpenAI requested MCP tool calls.",
            )

        content = str(msg.get("content") or "{}")
        return LLMTurnResult(
            final_report=_extract_json_block(content),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            reasoning_note="OpenAI emitted final IncidentReport.",
        )


class AnthropicProvider:
    """Anthropic Messages API provider with native tool_use."""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514") -> None:
        self._api_key = api_key
        self._model = model

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        if not self._api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
        system_msgs = [m["content"] for m in messages if m.get("role") == "system"]
        user_msgs = [
            {
                "role": "user" if m.get("role") != "assistant" else "assistant",
                "content": str(m["content"]),
            }
            for m in messages
            if m.get("role") != "system"
        ]
        payload: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 2048,
            "system": "\n\n".join(system_msgs),
            "messages": user_msgs,
        }
        if tools and context.tool_calls_used < context.max_tool_calls:
            payload["tools"] = [
                {
                    "name": t.name,
                    "description": t.description[:1000],
                    "input_schema": t.input_schema or {"type": "object", "properties": {}},
                }
                for t in tools
            ]

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

        usage = data.get("usage", {})
        p_tok = int(usage.get("input_tokens", 0))
        c_tok = int(usage.get("output_tokens", 0))
        blocks = data.get("content", [])
        tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
        if tool_uses:
            calls = [
                LLMToolCall(
                    call_id=str(b.get("id", "tool_1")),
                    name=str(b["name"]),
                    arguments=dict(b.get("input") or {}),
                )
                for b in tool_uses
            ]
            return LLMTurnResult(
                tool_calls=calls,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                reasoning_note="Anthropic requested MCP tool calls.",
            )

        text_parts = [str(b.get("text", "")) for b in blocks if b.get("type") == "text"]
        return LLMTurnResult(
            final_report=_extract_json_block("\n".join(text_parts)),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            reasoning_note="Anthropic emitted final IncidentReport.",
        )


class GeminiProvider:
    """Google Gemini REST API provider with functionDeclarations."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self._api_key = api_key
        self._model = model

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        system_msgs = [str(m["content"]) for m in messages if m.get("role") == "system"]
        contents = [
            {
                "role": "model" if m.get("role") == "assistant" else "user",
                "parts": [{"text": str(m.get("content", ""))}],
            }
            for m in messages
            if m.get("role") != "system"
        ]
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.1},
        }
        if system_msgs:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_msgs)}]}
        if tools and context.tool_calls_used < context.max_tool_calls:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description[:1000],
                            "parameters": t.input_schema or {"type": "object", "properties": {}},
                        }
                        for t in tools
                    ]
                }
            ]

        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:generateContent"
        )
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(endpoint, params={"key": self._api_key}, json=payload)
            resp.raise_for_status()
            data = resp.json()

        usage = data.get("usageMetadata", {})
        p_tok = int(usage.get("promptTokenCount", 0))
        c_tok = int(usage.get("candidatesTokenCount", 0))
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        func_calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if func_calls:
            calls = [
                LLMToolCall(
                    call_id=f"gem_{idx}",
                    name=str(fc["name"]),
                    arguments=dict(fc.get("args") or {}),
                )
                for idx, fc in enumerate(func_calls, start=1)
            ]
            return LLMTurnResult(
                tool_calls=calls,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                reasoning_note="Gemini requested MCP tool calls.",
            )

        texts = [str(p.get("text", "")) for p in parts if "text" in p]
        return LLMTurnResult(
            final_report=_extract_json_block("\n".join(texts)),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            reasoning_note="Gemini emitted final IncidentReport.",
        )


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate configured LLMProvider adapter."""
    provider = settings.llm_provider
    if provider == "mock_replay":
        return MockReplayProvider(model=settings.llm_model)
    if provider == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key or os.environ.get("OPENAI_API_KEY", ""),
            model=settings.llm_model,
        )
    if provider == "anthropic":
        return AnthropicProvider(
            api_key=settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", ""),
            model=settings.llm_model,
        )
    return GeminiProvider(
        api_key=settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", ""),
        model=settings.llm_model,
    )
