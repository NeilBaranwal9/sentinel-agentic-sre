from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from sentinel_agent.config import Settings
from sentinel_agent.cost import estimate_tokens
from sentinel_agent.mcp_client import MCPToolSpec
from sentinel_agent.remediation.ts_analysis import (
    extract_expected_received_tokens,
    extract_test_block_tokens,
    find_best_scoped_line_replacement,
)
from sentinel_agent.schemas import RootCauseCategory, SeverityLevel

logger = logging.getLogger("sentinel.llm")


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
    source_type: str = "alertmanager"
    test_failure: dict[str, Any] | None = None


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
        file_contents: dict[str, str] = {}
        code_matches: list[dict[str, Any]] = []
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
                if isinstance(rel, str) and rel:
                    if rel not in files_read:
                        files_read.append(rel)
                    content = data.get("content")
                    if isinstance(content, str):
                        file_contents[rel] = content
            elif obs.tool_name == "search_code":
                for match in data.get("matches", []):
                    if isinstance(match, dict):
                        code_matches.append(match)

        return {
            "firing_alerts": firing_alerts,
            "health_by_service": health_by_service,
            "traces_by_id": traces_by_id,
            "trace_details": trace_details,
            "db_span_counts": db_span_counts,
            "commits": commits,
            "runbooks_found": runbooks_found,
            "files_read": files_read,
            "file_contents": file_contents,
            "code_matches": code_matches,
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
            or (
                "HighMemoryUsage" in alert_names
                and context.alert_name not in {"HighP95Latency", "DBPoolExhausted"}
                and not has_active_load_trace
            )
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

    @staticmethod
    def _extract_test_failure_clues(
        tf: dict[str, Any],
    ) -> tuple[str, list[str], list[tuple[str, str]]]:
        """Extract failing test path, block/symbol keywords, and (actual, expected) pairs."""
        raw = "\n".join(str(tf.get(k) or "") for k in ("error_message", "raw_output"))
        test_file = str(tf.get("test_file") or "").strip().replace("\\", "/")
        if not test_file:
            m = re.search(r"([A-Za-z0-9_./-]+\.(?:test|spec)\.[jt]sx?)", raw)
            if m:
                test_file = m.group(1)

        keywords = extract_test_block_tokens("", str(tf.get("test_name") or ""), raw)
        pairs = extract_expected_received_tokens(raw)
        for act_tok, _ in pairs:
            keywords.append(act_tok.split(".")[-1])
        return test_file, list(dict.fromkeys(keywords)), pairs

    async def _step_test_failure(
        self,
        context: TriageContext,
        available: set[str],
        parsed: dict[str, Any],
        prompt_tokens: int,
    ) -> LLMTurnResult:
        """Investigate non-Prometheus test failures via mcp-repo commits, search, and files."""
        remaining = max(0, context.max_tool_calls - context.tool_calls_used)
        tf = context.test_failure or {}
        if remaining == 0:
            report = self._build_test_failure_report(context, parsed)
            return LLMTurnResult(
                final_report=report,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(json.dumps(report)),
                reasoning_note="Reached tool budget; synthesizing grounded test regression report.",
            )

        test_file, keywords, pairs = self._extract_test_failure_clues(tf)
        planned: list[LLMToolCall] = []

        # Step 1: Inspect git commits + failing test file
        if "get_recent_commits" in available and not self._already_called(
            context, "get_recent_commits", {"limit": 5}
        ):
            planned.append(
                LLMToolCall(
                    name="get_recent_commits",
                    arguments={"limit": 5},
                    call_id="mock_tf_commits",
                )
            )
        if test_file and "read_source_file" in available:
            tf_args = {"relative_path": test_file, "start_line": 1, "end_line": 120}
            if not self._already_called(context, "read_source_file", tf_args):
                planned.append(
                    LLMToolCall(
                        name="read_source_file",
                        arguments=tf_args,
                        call_id="mock_tf_testfile",
                    )
                )
        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note="Inspecting recent git commits and failing test file via mcp-repo.",
            )

        # Step 2: Search src directory using identifiers from the test file or error diff
        block_types: list[str] = []
        if test_file and test_file in parsed["file_contents"]:
            test_text = parsed["file_contents"][test_file]
            test_name = str(tf.get("test_name") or "").split(">")[-1].strip()
            if test_name and test_name in test_text:
                pos = test_text.find(test_name)
                next_case = test_text.find("\n  it(", pos + len(test_name))
                end_pos = next_case if next_case > pos else pos + 450
                snippet = test_text[pos:end_pos]
                for m in re.findall(r"type:\s*['\"]([a-zA-Z0-9_-]+)['\"]", snippet):
                    if m not in block_types and m != "debug_print":
                        block_types.append(m)
        extra_keywords = list(dict.fromkeys([*block_types, *keywords]))

        mapped_src = ""
        if test_file:
            mapped_src = re.sub(r"^tests/", "src/", test_file)
            mapped_src = re.sub(r"\.(test|spec)(\.[jt]sx?)$", r"\2", mapped_src)

        if "search_code" in available:
            search_pattern = (extra_keywords[0] if extra_keywords else "") or (
                pairs[0][0] if pairs else "export"
            )
            sc_args = {"pattern": search_pattern, "directory": "src"}
            if not self._already_called(context, "search_code", sc_args):
                planned.append(
                    LLMToolCall(
                        name="search_code",
                        arguments=sc_args,
                        call_id="mock_tf_search",
                    )
                )

        candidate_files: list[str] = []
        for match in parsed["code_matches"]:
            fpath = str(match.get("file") or "")
            if fpath and fpath not in candidate_files:
                candidate_files.append(fpath)
        source_hint = str(tf.get("source_hint") or "").strip().replace("\\", "/")
        for hint in (source_hint, mapped_src):
            if hint and hint not in candidate_files:
                candidate_files.append(hint)

        if "read_source_file" in available:
            for idx, src_path in enumerate(candidate_files[:2], start=1):
                src_args = {"relative_path": src_path, "start_line": 1, "end_line": 120}
                if not self._already_called(context, "read_source_file", src_args):
                    planned.append(
                        LLMToolCall(
                            name="read_source_file",
                            arguments=src_args,
                            call_id=f"mock_tf_src_{idx}",
                        )
                    )

        if planned:
            batch = planned[:remaining]
            return LLMTurnResult(
                tool_calls=batch,
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(str(batch)),
                reasoning_note=(
                    "Inspecting implicated TypeScript/JS source implementation via mcp-repo."
                ),
            )

        report = self._build_test_failure_report(context, parsed)
        return LLMTurnResult(
            final_report=report,
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(json.dumps(report)),
            reasoning_note="Completed grounded code and commit inspection for test failure.",
        )

    def _build_test_failure_report(
        self, context: TriageContext, parsed: dict[str, Any]
    ) -> dict[str, Any]:
        tf = context.test_failure or {}
        test_file, _, pairs = self._extract_test_failure_clues(tf)
        cited_files = [f for f in parsed["files_read"] if f]
        src_files = [f for f in cited_files if f != test_file and not f.startswith("tests/")]
        primary_src = src_files[0] if src_files else (cited_files[0] if cited_files else "")
        commits = parsed["commits"]
        latest_commit = commits[0] if commits else {}
        commit_sha = str(tf.get("commit_sha") or latest_commit.get("sha") or "")
        commit_subj = str(latest_commit.get("subject") or "")

        diff_lines: list[str] = []
        matched_pair: tuple[str, str] | None = pairs[0] if pairs else None
        if primary_src and primary_src in parsed["file_contents"] and pairs:
            raw_content = parsed["file_contents"][primary_src]
            clean_src = "\n".join(re.sub(r"^\d+:\s?", "", ln) for ln in raw_content.splitlines())
            raw_test = parsed["file_contents"].get(test_file, "")
            clean_test = "\n".join(re.sub(r"^\d+:\s?", "", ln) for ln in raw_test.splitlines())
            raw_err = "\n".join(str(tf.get(k) or "") for k in ("error_message", "raw_output"))
            scope_tokens = extract_test_block_tokens(
                clean_test, str(tf.get("test_name") or ""), raw_err
            )
            hit = find_best_scoped_line_replacement(clean_src, pairs, scope_tokens)
            if hit is not None:
                _, old_ln, new_ln, act_tok, exp_tok = hit
                matched_pair = (act_tok, exp_tok)
                diff_lines = [
                    f"--- a/{primary_src}",
                    f"+++ b/{primary_src}",
                    f"-{old_ln.rstrip()}",
                    f"+{new_ln.rstrip()}",
                ]
        fallback_target = primary_src or test_file
        failed_case = tf.get("test_name") or "test suite"
        remediation_diff = "\n".join(diff_lines) or (
            f"# Inspect {fallback_target} against failing assertion in {failed_case}."
        )

        ref_target = f"{test_file or tf.get('command', 'npm test')} :: {failed_case}"
        err_preview = str(tf.get("error_message") or tf.get("raw_output") or "Test failure")[:280]
        evidence: list[dict[str, str]] = [
            {
                "kind": "test",
                "source": str(tf.get("runner") or "test_runner"),
                "reference": ref_target,
                "summary": err_preview,
            }
        ]
        if commit_sha:
            evidence.append(
                {
                    "kind": "commit",
                    "source": "mcp-repo",
                    "reference": commit_sha[:12],
                    "summary": commit_subj or "Latest branch commit inspected via mcp-repo.",
                }
            )
        for fpath in cited_files[:4]:
            evidence.append(
                {
                    "kind": "code",
                    "source": "mcp-repo",
                    "reference": fpath,
                    "summary": f"Inspected '{fpath}' via mcp-repo.",
                }
            )

        mismatch_desc = (
            f"Expected `{matched_pair[1]}` instead of `{matched_pair[0]}`"
            if matched_pair
            else "Test expectation mismatch"
        )
        return {
            "incident_id": context.incident_id,
            "root_cause_category": "code_regression",
            "severity": "high",
            "is_false_positive": False,
            "affected_service": context.service,
            "title": (
                f"Code regression in {primary_src or context.service} "
                f"failing {tf.get('test_name') or test_file or 'tests'}"
            ),
            "summary": (
                f"{mismatch_desc} detected by `{tf.get('command', 'npm test')}` "
                f"in {test_file or context.service}; verified in {primary_src or 'source tree'}."
            ),
            "root_cause_explanation": (
                f"Test runner `{tf.get('runner', 'vitest')}` failed `{tf.get('test_name', '')}` "
                f"in `{test_file}`. Inspection of git commit `{commit_sha[:12]}` "
                f"({commit_subj}) and source file `{primary_src}` confirms {mismatch_desc.lower()}."
            ),
            "confidence": 0.96 if primary_src and matched_pair else 0.78,
            "cited_trace_ids": [],
            "cited_files": cited_files,
            "runbook_used": "",
            "evidence": evidence,
            "remediation_summary": (
                f"Restore `{matched_pair[1]}` in `{primary_src}` (replacing `{matched_pair[0]}`) "
                "and verify npm test, lint, and build pass."
                if matched_pair and primary_src
                else f"Fix regression in `{primary_src or test_file}` and re-run test suite."
            ),
            "remediation_diff": remediation_diff,
            "recommended_action": "apply_patch",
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

        if context.source_type == "test_runner":
            return await self._step_test_failure(context, available, parsed, prompt_tokens)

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
                    bool(t.get("has_error")),
                    float(t.get("duration_ms") or 0.0) >= 200.0,
                    int(t.get("span_count") or 0) >= 20,
                    int(t.get("start_time_us") or 0),
                    float(t.get("duration_ms") or 0.0),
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


def _to_openai_tools(tools: list[MCPToolSpec], max_desc_len: int = 1000) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description[:max_desc_len],
                "parameters": t.input_schema or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def _coerce_tool_args_dict(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            loaded = json.loads(raw_args)
            return dict(loaded) if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            tool_calls_out = []
            for idx, tc in enumerate(m["tool_calls"], start=1):
                fn = tc.get("function", {})
                args_val = fn.get("arguments", {})
                args_str = args_val if isinstance(args_val, str) else json.dumps(args_val)
                tool_calls_out.append(
                    {
                        "id": str(tc.get("id") or f"call_{idx}"),
                        "type": "function",
                        "function": {"name": str(fn.get("name") or ""), "arguments": args_str},
                    }
                )
            formatted.append(
                {
                    "role": "assistant",
                    "content": str(m.get("content") or "") or None,
                    "tool_calls": tool_calls_out,
                }
            )
        elif role == "tool":
            formatted.append(
                {
                    "role": "tool",
                    "tool_call_id": str(m.get("tool_call_id") or "call_1"),
                    "content": str(m.get("content", "")),
                }
            )
        else:
            formatted.append({"role": role, "content": str(m.get("content", ""))})
    return formatted


def _to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "system":
            continue
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            blocks: list[dict[str, Any]] = []
            text_part = str(m.get("content") or "").strip()
            if text_part:
                blocks.append({"type": "text", "text": text_part})
            for idx, tc in enumerate(m["tool_calls"], start=1):
                fn = tc.get("function", {})
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or f"call_{idx}"),
                        "name": str(fn.get("name") or ""),
                        "input": _coerce_tool_args_dict(fn.get("arguments")),
                    }
                )
            if blocks:
                out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            result_block = {
                "type": "tool_result",
                "tool_use_id": str(m.get("tool_call_id") or "call_1"),
                "content": str(m.get("content", "")),
            }
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(result_block)
            else:
                out.append({"role": "user", "content": [result_block]})
        else:
            out.append(
                {
                    "role": "assistant" if role == "assistant" else "user",
                    "content": str(m.get("content", "")),
                }
            )
    return out


def _to_gemini_contents(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "system":
            continue
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            parts: list[dict[str, Any]] = [
                {
                    "functionCall": {
                        "name": str(tc.get("function", {}).get("name") or ""),
                        "args": _coerce_tool_args_dict(tc.get("function", {}).get("arguments")),
                    }
                }
                for tc in m["tool_calls"]
            ]
            if parts:
                contents.append({"role": "model", "parts": parts})
        elif role == "tool":
            part = {
                "functionResponse": {
                    "name": str(m.get("tool_name") or "mcp_tool"),
                    "response": {"content": str(m.get("content", ""))},
                }
            }
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
        else:
            contents.append(
                {
                    "role": "model" if role == "assistant" else "user",
                    "parts": [{"text": str(m.get("content", ""))}],
                }
            )
    return contents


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
            "messages": _to_openai_messages(messages),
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
        user_msgs = _to_anthropic_messages(messages)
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
        contents = _to_gemini_contents(messages)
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


_VALID_CATEGORIES: set[str] = {
    "db_pool_exhaustion",
    "downstream_latency_spike",
    "bad_config_env",
    "memory_leak_pressure",
    "n_plus_one_query",
    "false_positive_traffic_burst",
    "code_regression",
    "unknown",
}
_VALID_SEVERITIES: set[str] = {"critical", "high", "warning", "info"}
_VALID_ACTIONS: set[str] = {"apply_patch", "rollback_config", "scale_or_tune", "no_action_needed"}
_VALID_EVIDENCE_KINDS: set[str] = {"metric", "trace", "code", "runbook", "commit", "alert", "test"}


def _normalize_report_payload(raw: dict[str, Any], context: TriageContext) -> dict[str, Any]:
    """Normalize local/cloud LLM JSON output cleanly into strict IncidentReport shape."""
    data = dict(raw)
    data["incident_id"] = str(data.get("incident_id") or context.incident_id)

    raw_cat = str(data.get("root_cause_category") or "unknown").strip().lower()
    if raw_cat not in _VALID_CATEGORIES:
        if "pool" in raw_cat or "db" in raw_cat:
            raw_cat = "db_pool_exhaustion"
        elif "latency" in raw_cat or "timeout" in raw_cat or "slow" in raw_cat:
            raw_cat = "downstream_latency_spike"
        elif "config" in raw_cat or "tax" in raw_cat or "pricing" in raw_cat:
            raw_cat = "bad_config_env"
        elif "memory" in raw_cat or "leak" in raw_cat or "oom" in raw_cat:
            raw_cat = "memory_leak_pressure"
        elif "n+1" in raw_cat or "n_plus_one" in raw_cat or "query" in raw_cat:
            raw_cat = "n_plus_one_query"
        elif "false" in raw_cat or "traffic" in raw_cat or "load" in raw_cat or "burst" in raw_cat:
            raw_cat = "false_positive_traffic_burst"
        elif "regress" in raw_cat or "test" in raw_cat or "code" in raw_cat or "bug" in raw_cat:
            raw_cat = "code_regression"
        else:
            raw_cat = "unknown"
    data["root_cause_category"] = raw_cat

    raw_sev = str(data.get("severity") or "warning").strip().lower()
    if raw_sev == "medium":
        raw_sev = "warning"
    elif raw_sev == "low":
        raw_sev = "info"
    elif raw_sev not in _VALID_SEVERITIES:
        raw_sev = "warning"
    data["severity"] = raw_sev

    is_fp = data.get("is_false_positive")
    if isinstance(is_fp, str):
        data["is_false_positive"] = is_fp.strip().lower() in {"true", "1", "yes"}
    else:
        data["is_false_positive"] = (
            bool(is_fp) if is_fp is not None else (raw_cat == "false_positive_traffic_burst")
        )

    data["affected_service"] = str(data.get("affected_service") or context.service)
    data["title"] = str(data.get("title") or f"{raw_cat} on {data['affected_service']}")
    data["summary"] = str(data.get("summary") or data["title"])
    data["root_cause_explanation"] = str(data.get("root_cause_explanation") or data["summary"])

    try:
        conf = float(data.get("confidence", 0.75))
    except (TypeError, ValueError):
        conf = 0.75
    data["confidence"] = round(max(0.0, min(1.0, conf)), 4)

    for list_key in ("cited_trace_ids", "cited_files"):
        val = data.get(list_key)
        if isinstance(val, str):
            data[list_key] = [v.strip() for v in val.split(",") if v.strip()]
        elif isinstance(val, list):
            data[list_key] = [str(v).strip() for v in val if str(v).strip()]
        else:
            data[list_key] = []

    data["runbook_used"] = str(data.get("runbook_used") or "")

    raw_evidence = data.get("evidence")
    norm_evidence: list[dict[str, str]] = []
    if isinstance(raw_evidence, list):
        for item in raw_evidence:
            if isinstance(item, dict):
                kind = str(item.get("kind") or "alert").lower()
                if kind not in _VALID_EVIDENCE_KINDS:
                    kind = "alert"
                norm_evidence.append(
                    {
                        "kind": kind,
                        "source": str(item.get("source") or "sentinel"),
                        "reference": str(item.get("reference") or context.alert_name),
                        "summary": str(item.get("summary") or "Observed evidence"),
                    }
                )
            elif isinstance(item, str) and item.strip():
                norm_evidence.append(
                    {
                        "kind": "alert",
                        "source": "sentinel",
                        "reference": context.alert_name,
                        "summary": item.strip()[:300],
                    }
                )
    data["evidence"] = norm_evidence

    data["remediation_summary"] = str(
        data.get("remediation_summary") or "Review grounded evidence and remediate target service."
    )
    data["remediation_diff"] = str(
        data.get("remediation_diff") or "# Review service configuration and source code."
    )

    raw_action = str(data.get("recommended_action") or "").strip().lower()
    if raw_action not in _VALID_ACTIONS:
        if raw_cat == "false_positive_traffic_burst":
            raw_action = "no_action_needed"
        elif raw_cat == "bad_config_env":
            raw_action = "rollback_config"
        elif raw_cat == "unknown":
            raw_action = "scale_or_tune"
        else:
            raw_action = "apply_patch"
    data["recommended_action"] = raw_action
    return data


class OllamaProvider:
    """Zero-cost local Ollama /api/chat provider supporting Qwen 2.5 tool calling."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "qwen2.5:7b",
        timeout_seconds: float = 240.0,
        num_ctx: int = 8192,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._num_ctx = num_ctx
        self._injected_client = client

    async def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        endpoint = f"{self._base_url}/api/chat"
        started = time.perf_counter()
        try:
            if self._injected_client is not None:
                resp = await self._injected_client.post(endpoint, json=payload)
            else:
                http_timeout = httpx.Timeout(self._timeout, connect=10.0)
                async with httpx.AsyncClient(timeout=http_timeout) as client:
                    resp = await client.post(endpoint, json=payload)
        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Failed connecting to Ollama at {self._base_url} ({type(exc).__name__}: {exc}). "
                "Ensure Ollama is running locally (e.g. 'ollama serve') and reachable."
            ) from exc

        if resp.status_code == 404:
            raise RuntimeError(
                f"Ollama model '{self._model}' not found at {self._base_url}. "
                f"Run 'ollama pull {self._model}' to download it."
            )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        elapsed = time.perf_counter() - started
        msg = data.get("message", {})
        logger.info(
            "Ollama /api/chat model=%s elapsed=%.2fs prompt_tokens=%s completion_tokens=%s "
            "tool_calls=%d",
            self._model,
            elapsed,
            data.get("prompt_eval_count", 0),
            data.get("eval_count", 0),
            len(msg.get("tool_calls") or []),
        )
        return data

    def _build_ollama_messages(
        self, messages: list[dict[str, Any]], force_json: bool
    ) -> list[dict[str, Any]]:
        formatted: list[dict[str, Any]] = []
        for m in messages:
            role = str(m.get("role", "user"))
            entry: dict[str, Any] = {
                "role": role,
                "content": str(m.get("content", "")),
            }
            if role == "assistant" and isinstance(m.get("tool_calls"), list):
                norm_calls: list[dict[str, Any]] = []
                for idx, tc in enumerate(m["tool_calls"]):
                    fn = tc.get("function", {})
                    norm_calls.append(
                        {
                            "type": "function",
                            "function": {
                                "index": idx,
                                "name": str(fn.get("name") or ""),
                                "arguments": _coerce_tool_args_dict(fn.get("arguments")),
                            },
                        }
                    )
                if norm_calls:
                    entry["tool_calls"] = norm_calls
            elif role == "tool" and m.get("tool_name"):
                entry["tool_name"] = str(m["tool_name"])
            formatted.append(entry)
        if force_json:
            formatted.append(
                {
                    "role": "user",
                    "content": (
                        "Stop calling tools and return ONLY the valid JSON object matching "
                        "the IncidentReport schema based strictly on tool outputs received."
                    ),
                }
            )
        return formatted

    @staticmethod
    def _parse_tool_calls(
        raw_calls: list[dict[str, Any]], context: TriageContext
    ) -> list[LLMToolCall]:
        seen = {
            (obs.tool_name, json.dumps(obs.arguments, sort_keys=True))
            for obs in context.observations
        }
        calls: list[LLMToolCall] = []
        for idx, tc in enumerate(raw_calls, start=1):
            fn = tc.get("function", {})
            name = str(fn.get("name") or "")
            args = _coerce_tool_args_dict(fn.get("arguments", {}))
            if not name:
                continue
            key = (name, json.dumps(args, sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            calls.append(
                LLMToolCall(
                    call_id=str(tc.get("id") or f"ollama_{context.tool_calls_used}_{idx}"),
                    name=name,
                    arguments=args,
                )
            )
        return calls

    @staticmethod
    def _looks_like_incident_report(parsed: dict[str, Any]) -> bool:
        if "root_cause_category" in parsed:
            return True
        return ("summary" in parsed and "remediation_summary" in parsed) or (
            "root_cause_summary" in parsed and "remediation_steps" in parsed
        )

    def _extract_prose_tool_calls(
        self,
        content: str,
        parsed: dict[str, Any],
        available_names: set[str],
        context: TriageContext,
    ) -> list[LLMToolCall]:
        if isinstance(parsed.get("name"), str) and parsed["name"] in available_names:
            raw_args = parsed.get("arguments", parsed.get("parameters", {}))
            return self._parse_tool_calls(
                [{"function": {"name": parsed["name"], "arguments": raw_args}}],
                context,
            )
        for name in sorted(available_names, key=len, reverse=True):
            if re.search(rf"(?<![a-zA-Z0-9_]){re.escape(name)}(?![a-zA-Z0-9_])", content):
                return self._parse_tool_calls(
                    [{"function": {"name": name, "arguments": parsed}}],
                    context,
                )
        return []

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        allow_tools = bool(tools) and (context.tool_calls_used < context.max_tool_calls)
        options = {"temperature": 0.1, "num_ctx": self._num_ctx, "num_predict": 1200}
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": self._build_ollama_messages(messages, force_json=not allow_tools),
            "stream": False,
            "keep_alive": "15m",
            "options": options,
        }
        if allow_tools:
            payload["tools"] = _to_openai_tools(tools, max_desc_len=240)
        else:
            payload["format"] = "json"

        data = await self._post_chat(payload)
        p_tok = int(data.get("prompt_eval_count", 0))
        c_tok = int(data.get("eval_count", 0))
        msg = data.get("message", {})

        raw_calls = msg.get("tool_calls") or []
        if allow_tools and raw_calls:
            deduped = self._parse_tool_calls(raw_calls, context)
            if deduped:
                return LLMTurnResult(
                    tool_calls=deduped,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    reasoning_note=f"Ollama ({self._model}) requested MCP tool calls.",
                )

        content = str(msg.get("content") or "")
        available_names = {t.name for t in tools}
        try:
            parsed = _extract_json_block(content)
            if not allow_tools or self._looks_like_incident_report(parsed):
                return LLMTurnResult(
                    final_report=_normalize_report_payload(parsed, context),
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    reasoning_note=f"Ollama ({self._model}) emitted IncidentReport.",
                )
            fallback_calls = self._extract_prose_tool_calls(
                content, parsed, available_names, context
            )
            if fallback_calls:
                return LLMTurnResult(
                    tool_calls=fallback_calls,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    reasoning_note=f"Ollama ({self._model}) requested tool via JSON content.",
                )
        except (ValueError, json.JSONDecodeError):
            pass

        if allow_tools:
            # Re-prompt once with format=json when model returned prose or partial JSON
            synth_payload: dict[str, Any] = {
                "model": self._model,
                "messages": self._build_ollama_messages(messages, force_json=True),
                "stream": False,
                "format": "json",
                "keep_alive": "15m",
                "options": options,
            }
            synth_data = await self._post_chat(synth_payload)
            p_tok += int(synth_data.get("prompt_eval_count", 0))
            c_tok += int(synth_data.get("eval_count", 0))
            synth_content = str(synth_data.get("message", {}).get("content") or "{}")
            return LLMTurnResult(
                final_report=_normalize_report_payload(_extract_json_block(synth_content), context),
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                reasoning_note=f"Ollama ({self._model}) synthesized JSON report.",
            )

        raise ValueError(f"Ollama ({self._model}) failed to emit valid IncidentReport JSON.")


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate configured LLMProvider adapter."""
    provider = settings.llm_provider
    if provider == "mock_replay":
        return MockReplayProvider(model=settings.llm_model)
    if provider == "ollama":
        return OllamaProvider(
            base_url=(
                settings.ollama_base_url
                or os.environ.get("OLLAMA_BASE_URL")
                or "http://localhost:11434"
            ),
            model=settings.llm_model or "qwen2.5:7b",
            timeout_seconds=settings.ollama_timeout_seconds,
            num_ctx=settings.ollama_num_ctx,
        )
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
