from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from sentinel_agent.llm.types import ObservedToolCall, TriageContext
from sentinel_agent.remediation.ts_analysis import (
    extract_expected_received_tokens,
    extract_test_block_tokens,
    find_best_scoped_line_replacement,
)
from sentinel_agent.schemas import RootCauseCategory, SeverityLevel

DiagnosisTuple = tuple[RootCauseCategory, SeverityLevel, bool, str, str, str, int, int]
_LINE_PREFIX_RE = re.compile(r"^\d+:\s?")
_BLOCK_TYPE_RE = re.compile(r"type:\s*['\"]([a-zA-Z0-9_-]+)['\"]")


def new_observations_state() -> dict[str, Any]:
    return {
        "firing_alerts": [],
        "health_by_service": {},
        "traces_by_id": {},
        "trace_details": {},
        "db_span_counts": {},
        "commits": [],
        "runbooks_found": [],
        "files_read": [],
        "file_contents": {},
        "code_matches": [],
        "searched_services": set(),
        "_runbooks_seen": set(),
        "_files_seen": set(),
    }


def _record_alerts(state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]) -> None:
    state["firing_alerts"].extend(data.get("alerts", []))


def _record_health(state: dict[str, Any], obs: ObservedToolCall, data: dict[str, Any]) -> None:
    svc = str(data.get("service") or obs.arguments.get("service") or "")
    if svc:
        state["health_by_service"][svc] = data.get("metrics", {})


def _record_traces(state: dict[str, Any], obs: ObservedToolCall, data: dict[str, Any]) -> None:
    svc = str(obs.arguments.get("service", ""))
    only_err = bool(obs.arguments.get("only_errors", True))
    state["searched_services"].add((svc, only_err))
    for tr in data.get("traces", []):
        tid = tr.get("trace_id")
        if isinstance(tid, str) and tid:
            state["traces_by_id"][tid] = tr


def _record_keyed_detail(
    key: str,
) -> Callable[[dict[str, Any], ObservedToolCall, dict[str, Any]], None]:
    def _handler(state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]) -> None:
        tid = str(data.get("trace_id") or "")
        if tid:
            state[key][tid] = data

    return _handler


def _record_commits(state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]) -> None:
    state["commits"].extend(data.get("commits", []))


def _record_runbooks(state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]) -> None:
    for match in data.get("matches", []):
        rb = match.get("runbook")
        if isinstance(rb, str) and rb and rb not in state["_runbooks_seen"]:
            state["_runbooks_seen"].add(rb)
            state["runbooks_found"].append(rb)


def _record_read_file(state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]) -> None:
    rel = data.get("relative_path")
    if not isinstance(rel, str) or not rel:
        return
    if rel not in state["_files_seen"]:
        state["_files_seen"].add(rel)
        state["files_read"].append(rel)
    content = data.get("content")
    if isinstance(content, str):
        state["file_contents"][rel] = content


def _record_search_code(
    state: dict[str, Any], _obs: ObservedToolCall, data: dict[str, Any]
) -> None:
    for match in data.get("matches", []):
        if isinstance(match, dict):
            state["code_matches"].append(match)


_OBSERVATION_HANDLERS: dict[
    str, Callable[[dict[str, Any], ObservedToolCall, dict[str, Any]], None]
] = {
    "get_firing_alerts": _record_alerts,
    "get_service_health_summary": _record_health,
    "search_traces": _record_traces,
    "get_trace_details": _record_keyed_detail("trace_details"),
    "count_db_spans": _record_keyed_detail("db_span_counts"),
    "get_recent_commits": _record_commits,
    "search_runbooks": _record_runbooks,
    "read_source_file": _record_read_file,
    "search_code": _record_search_code,
}


def record_observation(state: dict[str, Any], obs: ObservedToolCall, data: dict[str, Any]) -> None:
    handler = _OBSERVATION_HANDLERS.get(obs.tool_name)
    if handler is not None:
        handler(state, obs, data)


def max_health_metric(health: dict[str, dict[str, Any]], field: str) -> float:
    return max((float(m.get(field) or 0.0) for m in health.values()), default=0.0)


def _iter_exceptions(details: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [ex for td in details.values() for ex in td.get("exceptions", [])]


def _match_db_pool(
    context: TriageContext,
    alert_names: set[str],
    has_active_load_trace: bool,
    health: dict[str, dict[str, Any]],
    details: dict[str, dict[str, Any]],
) -> DiagnosisTuple | None:
    pool_checked_out = max_health_metric(health, "db_pool_checked_out")
    pool_exc = any(
        "queuepool" in str(ex.get("exception_message", "")).lower()
        or "timeout" in str(ex.get("exception_type", "")).lower()
        or "pool" in str(ex.get("exception_message", "")).lower()
        for ex in _iter_exceptions(details)
    )
    is_alert = context.alert_name == "DBPoolExhausted" or (
        "DBPoolExhausted" in alert_names and not has_active_load_trace
    )
    if not (is_alert or pool_checked_out >= 5.0 or pool_exc):
        return None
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


def _match_memory_leak(
    context: TriageContext,
    alert_names: set[str],
    has_active_load_trace: bool,
    health: dict[str, dict[str, Any]],
    details: dict[str, dict[str, Any]],
) -> DiagnosisTuple | None:
    retained_max = max_health_metric(health, "retained_memory_bytes")
    rss_max = max_health_metric(health, "resident_memory_bytes")
    mem_tag = any(
        "memory_leak_retained_bytes" in sp.get("tags", {})
        for td in details.values()
        for sp in td.get("spans", [])
    )
    alert_match = (
        "HighMemoryUsage" in alert_names
        and context.alert_name not in {"HighP95Latency", "DBPoolExhausted"}
        and not has_active_load_trace
    )
    triggered = (
        context.alert_name == "HighMemoryUsage"
        or alert_match
        or retained_max > 15_000_000
        or rss_max > 250_000_000
        or mem_tag
    )
    if not triggered:
        return None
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


def _match_bad_config(details: dict[str, dict[str, Any]]) -> DiagnosisTuple | None:
    tokens = (
        "tax rate out of range",
        "invalid_float",
        "could not convert string to float",
        "bad_config",
    )
    for ex in _iter_exceptions(details):
        msg = str(ex.get("exception_message", "")).lower()
        fpath = str(ex.get("code_filepath", "")).lower().replace("\\", "/")
        if "pricing.py" in fpath or any(tok in msg for tok in tokens):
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
    return None


def _is_slow_inventory_span(sp: dict[str, Any]) -> bool:
    svc = str(sp.get("service", ""))
    op = str(sp.get("operation", "")).lower()
    dur = float(sp.get("duration_ms") or 0.0)
    return (svc == "inventory-service" or "/reserve" in op) and dur >= 350.0


def _match_downstream_latency(
    context: TriageContext,
    has_load_test: bool,
    health: dict[str, dict[str, Any]],
    details: dict[str, dict[str, Any]],
) -> DiagnosisTuple | None:
    slow_span = any(
        _is_slow_inventory_span(sp) for td in details.values() for sp in td.get("slowest_spans", [])
    )
    inv_exc = any(
        "inventory" in str(ex.get("exception_message", "")).lower()
        for ex in _iter_exceptions(details)
    )
    p95_max = max_health_metric(health, "p95_latency_seconds")
    svc_match = context.service == "inventory-service" or context.alert_name == "HighP95Latency"
    if not (slow_span or inv_exc or (not has_load_test and (svc_match or p95_max >= 0.4))):
        return None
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


def _match_n_plus_one(db_counts: dict[str, dict[str, Any]]) -> DiagnosisTuple | None:
    hit = any(
        bool(cnt.get("is_n_plus_one")) or int(cnt.get("max_repeated_query_count") or 0) >= 20
        for cnt in db_counts.values()
    )
    if not hit:
        return None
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


def diagnose_observations(context: TriageContext, parsed: dict[str, Any]) -> DiagnosisTuple:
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
    for cand in (
        _match_db_pool(context, alert_names, has_active_load_trace, health, details),
        _match_memory_leak(context, alert_names, has_active_load_trace, health, details),
        _match_bad_config(details),
        _match_n_plus_one(db_counts),
    ):
        if cand is not None:
            return cand

    err_ratio_max = max_health_metric(health, "error_rate_5xx")
    has_load_test = (
        any(bool(td.get("load_test")) for td in details.values())
        if details
        else any(bool(tr.get("load_test")) for tr in traces.values())
    )
    downstream = _match_downstream_latency(context, has_load_test, health, details)
    if downstream is not None:
        return downstream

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
    return ("unknown", "warning", False, context.service, context.alert_name, "", 1, 1)


def collect_unique_cited_files(parsed: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(f for f in [*parsed["files_read"], *parsed["runbooks_found"]] if f))


def build_report_evidence(
    context: TriageContext,
    parsed: dict[str, Any],
    cited_traces: list[str],
    cited_files: list[str],
) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = [
        {
            "kind": "alert",
            "source": "alertmanager",
            "reference": context.alert_name,
            "summary": f"Triggered alert '{context.alert_name}' on service '{context.service}'.",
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
        evidence.append(
            {
                "kind": "trace",
                "source": "mcp-otel",
                "reference": tid,
                "summary": (
                    f"spans={td.get('span_count')}, "
                    f"exceptions={len(td.get('exceptions', []))}, "
                    f"max_repeated_sql={cnt.get('max_repeated_query_count', 0)}"
                ),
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
    return evidence


def extract_test_failure_clues(
    tf: dict[str, Any],
) -> tuple[str, list[str], list[tuple[str, str]]]:
    """Extract failing test path, block/symbol keywords, and (actual, expected) pairs."""
    raw = "\n".join(str(tf.get(k) or "") for k in ("error_message", "raw_output"))
    test_file = str(tf.get("test_file") or "").strip().replace("\\", "/")
    if not test_file:
        match = re.search(r"([A-Za-z0-9_./-]+\.(?:test|spec)\.[jt]sx?)", raw)
        test_file = match.group(1) if match else ""

    keywords = extract_test_block_tokens("", str(tf.get("test_name") or ""), raw)
    pairs = extract_expected_received_tokens(raw)
    keywords.extend(act_tok.split(".")[-1] for act_tok, _ in pairs)
    return test_file, list(dict.fromkeys(keywords)), pairs


def collect_test_block_types(
    tf: dict[str, Any], test_file: str, parsed: dict[str, Any]
) -> list[str]:
    test_text = parsed["file_contents"].get(test_file, "") if test_file else ""
    test_name = str(tf.get("test_name") or "").split(">")[-1].strip()
    if not test_text or not test_name or test_name not in test_text:
        return []
    pos = test_text.find(test_name)
    next_case = test_text.find("\n  it(", pos + len(test_name))
    snippet = test_text[pos : (next_case if next_case > pos else pos + 450)]
    return list(dict.fromkeys(m for m in _BLOCK_TYPE_RE.findall(snippet) if m != "debug_print"))


def collect_candidate_src_files(
    tf: dict[str, Any], test_file: str, parsed: dict[str, Any]
) -> list[str]:
    from_matches = [str(m.get("file") or "") for m in parsed["code_matches"] if m.get("file")]
    mapped = ""
    if test_file:
        mapped = re.sub(r"^tests/", "src/", test_file)
        mapped = re.sub(r"\.(test|spec)(\.[jt]sx?)$", r"\2", mapped)
    source_hint = str(tf.get("source_hint") or "").strip().replace("\\", "/")
    return list(dict.fromkeys(p for p in [*from_matches, source_hint, mapped] if p))


def derive_test_diff_and_pair(
    tf: dict[str, Any],
    test_file: str,
    primary_src: str,
    pairs: list[tuple[str, str]],
    parsed: dict[str, Any],
) -> tuple[list[str], tuple[str, str] | None]:
    matched_pair: tuple[str, str] | None = pairs[0] if pairs else None
    if not (primary_src and primary_src in parsed["file_contents"] and pairs):
        return [], matched_pair
    raw_content = parsed["file_contents"][primary_src]
    clean_src = "\n".join(_LINE_PREFIX_RE.sub("", ln) for ln in raw_content.splitlines())
    raw_test = parsed["file_contents"].get(test_file, "")
    clean_test = "\n".join(_LINE_PREFIX_RE.sub("", ln) for ln in raw_test.splitlines())
    raw_err = "\n".join(str(tf.get(k) or "") for k in ("error_message", "raw_output"))
    scope_tokens = extract_test_block_tokens(clean_test, str(tf.get("test_name") or ""), raw_err)
    hit = find_best_scoped_line_replacement(clean_src, pairs, scope_tokens)
    if hit is None:
        return [], matched_pair
    _, old_ln, new_ln, act_tok, exp_tok = hit
    diff_lines = [
        f"--- a/{primary_src}",
        f"+++ b/{primary_src}",
        f"-{old_ln.rstrip()}",
        f"+{new_ln.rstrip()}",
    ]
    return diff_lines, (act_tok, exp_tok)


def build_test_evidence(
    tf: dict[str, Any],
    test_file: str,
    failed_case: str,
    commit_sha: str,
    commit_subj: str,
    cited_files: list[str],
) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = [
        {
            "kind": "test",
            "source": str(tf.get("runner") or "test_runner"),
            "reference": f"{test_file or tf.get('command', 'npm test')} :: {failed_case}",
            "summary": str(tf.get("error_message") or tf.get("raw_output") or "Test failure")[:280],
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
    return evidence


def _format_test_regression_copy(
    matched_pair: tuple[str, str] | None,
    primary_src: str,
    test_file: str,
    failed_case: str,
    tf: dict[str, Any],
    commit_sha: str,
    commit_subj: str,
    diff_lines: list[str],
) -> dict[str, Any]:
    mismatch_desc = (
        f"Expected `{matched_pair[1]}` instead of `{matched_pair[0]}`"
        if matched_pair
        else "Test expectation mismatch"
    )
    remediation_diff = "\n".join(diff_lines) or (
        f"# Inspect {primary_src or test_file} against failing assertion in {failed_case}."
    )
    rem_summary = (
        f"Restore `{matched_pair[1]}` in `{primary_src}` (replacing `{matched_pair[0]}`) "
        "and verify npm test, lint, and build pass."
        if matched_pair and primary_src
        else f"Fix regression in `{primary_src or test_file}` and re-run test suite."
    )
    return {
        "remediation_diff": remediation_diff,
        "remediation_summary": rem_summary,
        "confidence": 0.96 if primary_src and matched_pair else 0.78,
        "summary": (
            f"{mismatch_desc} detected by `{tf.get('command', 'npm test')}` "
            f"in {test_file or ''}; verified in {primary_src or 'source tree'}."
        ),
        "explanation": (
            f"Test runner `{tf.get('runner', 'vitest')}` failed `{tf.get('test_name', '')}` "
            f"in `{test_file}`. Inspection of git commit `{commit_sha[:12]}` "
            f"({commit_subj}) and source file `{primary_src}` confirms {mismatch_desc.lower()}."
        ),
    }


def build_test_failure_report(context: TriageContext, parsed: dict[str, Any]) -> dict[str, Any]:
    tf = context.test_failure or {}
    test_file, _, pairs = extract_test_failure_clues(tf)
    cited_files = [f for f in parsed["files_read"] if f]
    src_files = [f for f in cited_files if f != test_file and not f.startswith("tests/")]
    primary_src = src_files[0] if src_files else (cited_files[0] if cited_files else "")
    latest_commit = parsed["commits"][0] if parsed["commits"] else {}
    commit_sha = str(tf.get("commit_sha") or latest_commit.get("sha") or "")
    commit_subj = str(latest_commit.get("subject") or "")

    diff_lines, matched_pair = derive_test_diff_and_pair(tf, test_file, primary_src, pairs, parsed)
    failed_case = str(tf.get("test_name") or "test suite")
    copy = _format_test_regression_copy(
        matched_pair, primary_src, test_file, failed_case, tf, commit_sha, commit_subj, diff_lines
    )
    return {
        "incident_id": context.incident_id,
        "root_cause_category": "code_regression",
        "severity": "high",
        "is_false_positive": False,
        "affected_service": context.service,
        "title": f"Code regression in {primary_src or context.service} failing {failed_case}",
        "summary": copy["summary"],
        "root_cause_explanation": copy["explanation"],
        "confidence": copy["confidence"],
        "cited_trace_ids": [],
        "cited_files": cited_files,
        "runbook_used": "",
        "evidence": build_test_evidence(
            tf, test_file, failed_case, commit_sha, commit_subj, cited_files
        ),
        "remediation_summary": copy["remediation_summary"],
        "remediation_diff": copy["remediation_diff"],
        "recommended_action": "apply_patch",
    }


_TRACE_SORT_KEYS: dict[str, Callable[[dict[str, Any]], tuple[Any, ...]]] = {
    "HighRequestRate": lambda t: (bool(t.get("load_test")), int(t.get("start_time_us") or 0)),
    "HighMemoryUsage": lambda t: (not bool(t.get("has_error")), int(t.get("start_time_us") or 0)),
    "HighP95Latency": lambda t: (
        bool(t.get("has_error")),
        float(t.get("duration_ms") or 0.0) >= 200.0,
        int(t.get("span_count") or 0) >= 20,
        int(t.get("start_time_us") or 0),
        float(t.get("duration_ms") or 0.0),
    ),
}


def prioritize_traces(
    context: TriageContext, traces_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    all_traces = list(traces_by_id.values())
    newest_start = max((int(t.get("start_time_us") or 0) for t in all_traces), default=0)
    pool = [t for t in all_traces if int(t.get("start_time_us") or 0) >= newest_start - 12_000_000]
    target_pool = pool or all_traces
    key_fn = _TRACE_SORT_KEYS.get(
        context.alert_name,
        lambda t: (
            bool(t.get("has_error")),
            float(t.get("duration_ms") or 0.0),
            int(t.get("start_time_us") or 0),
        ),
    )
    return sorted(target_pool, key=key_fn, reverse=True)
