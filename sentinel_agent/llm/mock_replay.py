from __future__ import annotations

import json
from typing import Any

from sentinel_agent.cost import estimate_tokens
from sentinel_agent.llm.mock_replay_rules import (
    DiagnosisTuple,
    build_report_evidence,
    build_test_failure_report,
    collect_candidate_src_files,
    collect_test_block_types,
    collect_unique_cited_files,
    diagnose_observations,
    extract_test_failure_clues,
    new_observations_state,
    prioritize_traces,
    record_observation,
)
from sentinel_agent.llm.templates import _REMEDIATION_TEMPLATES
from sentinel_agent.llm.types import (
    LLMToolCall,
    LLMTurnResult,
    TriageContext,
    _parse_json_safe,
)
from sentinel_agent.mcp_client import MCPToolSpec


def _collect_trace_services(context: TriageContext, parsed: dict[str, Any]) -> list[str]:
    from_alerts = [
        str(a.get("service"))
        for a in parsed["firing_alerts"]
        if isinstance(a.get("service"), str) and a.get("service")
    ]
    services = list(dict.fromkeys([context.service, *from_alerts]))
    if "order-service" not in services and len(services) < 2:
        services.append("order-service")
    return services[:2]


class MockReplayProvider:
    """Deterministic ReAct reasoner executing real MCP tools over live telemetry."""

    def __init__(self, model: str = "mock-sentinel-v1") -> None:
        self._model = model

    def _already_called(self, context: TriageContext, tool_name: str, args: dict[str, Any]) -> bool:
        key = (tool_name, json.dumps(args, sort_keys=True))
        return any(
            (obs.tool_name, json.dumps(obs.arguments, sort_keys=True)) == key
            for obs in context.observations
        )

    def _parse_observations(self, context: TriageContext) -> dict[str, Any]:
        state = new_observations_state()
        for obs in context.observations:
            if obs.is_error:
                continue
            data = _parse_json_safe(obs.raw_output)
            if data.get("status") != "error":
                record_observation(state, obs, data)
        return state

    def _diagnose(self, context: TriageContext, parsed: dict[str, Any]) -> DiagnosisTuple:
        return diagnose_observations(context, parsed)

    def _build_final_report(self, context: TriageContext, parsed: dict[str, Any]) -> dict[str, Any]:
        category, severity, is_fp, target_svc, _, expected_file, _, _ = self._diagnose(
            context, parsed
        )
        template = _REMEDIATION_TEMPLATES[category]
        cited_traces = (
            sorted(set(parsed["trace_details"].keys()) | set(parsed["db_span_counts"].keys()))
            or list(parsed["traces_by_id"].keys())[:2]
        )
        cited_files = collect_unique_cited_files(parsed)
        runbook_used = parsed["runbooks_found"][0] if parsed["runbooks_found"] else ""
        evidence = build_report_evidence(context, parsed, cited_traces, cited_files)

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

    def _plan_test_initial_calls(
        self, context: TriageContext, available: set[str], test_file: str
    ) -> list[LLMToolCall]:
        planned: list[LLMToolCall] = []
        if "get_recent_commits" in available and not self._already_called(
            context, "get_recent_commits", {"limit": 5}
        ):
            planned.append(
                LLMToolCall(
                    name="get_recent_commits", arguments={"limit": 5}, call_id="mock_tf_commits"
                )
            )
        if test_file and "read_source_file" in available:
            tf_args = {"relative_path": test_file, "start_line": 1, "end_line": 120}
            if not self._already_called(context, "read_source_file", tf_args):
                planned.append(
                    LLMToolCall(
                        name="read_source_file", arguments=tf_args, call_id="mock_tf_testfile"
                    )
                )
        return planned

    def _plan_test_search_call(
        self,
        context: TriageContext,
        available: set[str],
        parsed: dict[str, Any],
        tf: dict[str, Any],
        test_file: str,
        keywords: list[str],
        pairs: list[tuple[str, str]],
    ) -> list[LLMToolCall]:
        if "search_code" not in available:
            return []
        extra = list(dict.fromkeys([*collect_test_block_types(tf, test_file, parsed), *keywords]))
        pattern = (extra[0] if extra else "") or (pairs[0][0] if pairs else "export")
        sc_args = {"pattern": pattern, "directory": "src"}
        if self._already_called(context, "search_code", sc_args):
            return []
        return [LLMToolCall(name="search_code", arguments=sc_args, call_id="mock_tf_search")]

    def _plan_test_source_reads(
        self,
        context: TriageContext,
        available: set[str],
        parsed: dict[str, Any],
        tf: dict[str, Any],
        test_file: str,
    ) -> list[LLMToolCall]:
        if "read_source_file" not in available:
            return []
        planned: list[LLMToolCall] = []
        for idx, src_path in enumerate(
            collect_candidate_src_files(tf, test_file, parsed)[:2], start=1
        ):
            src_args = {"relative_path": src_path, "start_line": 1, "end_line": 120}
            if not self._already_called(context, "read_source_file", src_args):
                planned.append(
                    LLMToolCall(
                        name="read_source_file", arguments=src_args, call_id=f"mock_tf_src_{idx}"
                    )
                )
        return planned

    @staticmethod
    def _turn_with_calls(batch: list[LLMToolCall], prompt_tokens: int, note: str) -> LLMTurnResult:
        return LLMTurnResult(
            tool_calls=batch,
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(str(batch)),
            reasoning_note=note,
        )

    @staticmethod
    def _turn_with_report(report: dict[str, Any], prompt_tokens: int, note: str) -> LLMTurnResult:
        return LLMTurnResult(
            final_report=report,
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(json.dumps(report)),
            reasoning_note=note,
        )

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
            return self._turn_with_report(
                build_test_failure_report(context, parsed),
                prompt_tokens,
                "Reached tool budget; synthesizing grounded test regression report.",
            )

        test_file, keywords, pairs = extract_test_failure_clues(tf)
        initial = self._plan_test_initial_calls(context, available, test_file)
        if initial:
            return self._turn_with_calls(
                initial[:remaining],
                prompt_tokens,
                "Inspecting recent git commits and failing test file via mcp-repo.",
            )

        source_calls = [
            *self._plan_test_search_call(
                context, available, parsed, tf, test_file, keywords, pairs
            ),
            *self._plan_test_source_reads(context, available, parsed, tf, test_file),
        ]
        if source_calls:
            return self._turn_with_calls(
                source_calls[:remaining],
                prompt_tokens,
                "Inspecting implicated TypeScript/JS source implementation via mcp-repo.",
            )

        return self._turn_with_report(
            build_test_failure_report(context, parsed),
            prompt_tokens,
            "Completed grounded code and commit inspection for test failure.",
        )

    def _plan_baseline_calls(
        self, context: TriageContext, available: set[str]
    ) -> list[LLMToolCall]:
        candidates: tuple[tuple[str, dict[str, Any]], ...] = (
            ("get_firing_alerts", {}),
            ("get_service_health_summary", {"service": context.service, "minutes_back": 2}),
            ("get_recent_commits", {"limit": 5}),
        )
        planned: list[LLMToolCall] = []
        for name, args in candidates:
            if name in available and not self._already_called(context, name, args):
                planned.append(
                    LLMToolCall(name=name, arguments=args, call_id=f"mock_{len(planned) + 1}")
                )
        return planned

    def _plan_trace_search_calls(
        self, context: TriageContext, available: set[str], parsed: dict[str, Any]
    ) -> list[LLMToolCall]:
        if "search_traces" not in available:
            return []
        alert_names = {context.alert_name} | {
            str(a.get("alertname", "")) for a in parsed["firing_alerts"]
        }
        services = _collect_trace_services(context, parsed)
        prefer_all = bool(alert_names & {"HighP95Latency", "HighRequestRate", "HighMemoryUsage"})
        planned = self._build_trace_search_batch(
            context, services, only_errors=not prefer_all, prefix="mock_tr_"
        )
        if planned or parsed["traces_by_id"] or prefer_all:
            return planned
        return self._build_trace_search_batch(
            context, services, only_errors=False, prefix="mock_tr_all_"
        )

    def _build_trace_search_batch(
        self,
        context: TriageContext,
        services: list[str],
        *,
        only_errors: bool,
        prefix: str,
    ) -> list[LLMToolCall]:
        planned: list[LLMToolCall] = []
        for svc in services:
            args = {"service": svc, "lookback_minutes": 15, "only_errors": only_errors, "limit": 10}
            if not self._already_called(context, "search_traces", args):
                planned.append(
                    LLMToolCall(
                        name="search_traces", arguments=args, call_id=f"{prefix}{len(planned) + 1}"
                    )
                )
        return planned

    def _plan_trace_detail_calls(
        self, context: TriageContext, available: set[str], parsed: dict[str, Any]
    ) -> list[LLMToolCall]:
        prioritized = prioritize_traces(context, parsed["traces_by_id"])
        if not prioritized:
            return []
        tid = str(prioritized[0].get("trace_id") or "")
        if not tid:
            return []
        planned: list[LLMToolCall] = []
        for tool_name, prefix in (
            ("get_trace_details", "mock_det_"),
            ("count_db_spans", "mock_sql_"),
        ):
            args = {"trace_id": tid}
            if tool_name in available and not self._already_called(context, tool_name, args):
                planned.append(
                    LLMToolCall(
                        name=tool_name, arguments=args, call_id=f"{prefix}{len(planned) + 1}"
                    )
                )
        return planned

    def _plan_repo_calls(
        self, context: TriageContext, available: set[str], parsed: dict[str, Any]
    ) -> tuple[str, list[LLMToolCall]]:
        category, _, _, _, runbook_q, src_file, s_line, e_line = self._diagnose(context, parsed)
        planned: list[LLMToolCall] = []
        if "search_runbooks" in available:
            rb_args = {"query": runbook_q}
            if not self._already_called(context, "search_runbooks", rb_args):
                planned.append(
                    LLMToolCall(name="search_runbooks", arguments=rb_args, call_id="mock_rb_1")
                )
        if src_file and "read_source_file" in available:
            src_args = {"relative_path": src_file, "start_line": s_line, "end_line": e_line}
            if not self._already_called(context, "read_source_file", src_args):
                planned.append(
                    LLMToolCall(name="read_source_file", arguments=src_args, call_id="mock_src_1")
                )
        return category, planned

    async def step(
        self,
        messages: list[dict[str, Any]],
        tools: list[MCPToolSpec],
        context: TriageContext,
    ) -> LLMTurnResult:
        prompt_tokens = estimate_tokens(json.dumps(messages, default=str))
        remaining = max(0, context.max_tool_calls - context.tool_calls_used)
        available = {t.name for t in tools}
        parsed = self._parse_observations(context)

        if context.source_type == "test_runner":
            return await self._step_test_failure(context, available, parsed, prompt_tokens)
        if remaining == 0:
            return self._turn_with_report(
                self._build_final_report(context, parsed),
                prompt_tokens,
                "Reached tool budget; synthesizing final grounded report.",
            )

        for planner, note in (
            (
                self._plan_baseline_calls,
                "Collecting baseline alerts, health metrics, and recent commits.",
            ),
            (
                lambda c, a: self._plan_trace_search_calls(c, a, parsed),
                "Searching Jaeger traces across implicated services.",
            ),
            (
                lambda c, a: self._plan_trace_detail_calls(c, a, parsed),
                "Inspecting critical-path span trees and normalized SQL spans.",
            ),
        ):
            batch = planner(context, available)
            if batch:
                return self._turn_with_calls(batch[:remaining], prompt_tokens, note)

        category, repo_batch = self._plan_repo_calls(context, available, parsed)
        if repo_batch:
            return self._turn_with_calls(
                repo_batch[:remaining],
                prompt_tokens,
                f"Verifying runbook and source code for hypothesis '{category}'.",
            )

        return self._turn_with_report(
            self._build_final_report(context, parsed),
            prompt_tokens,
            "Completed multi-signal correlation and drafted grounded remediation.",
        )
