from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from sentinel_agent.mcp_client import MCPToolSpec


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
