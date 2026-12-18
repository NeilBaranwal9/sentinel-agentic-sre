from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from sentinel_agent.llm.cloud_adapters import _to_openai_tools
from sentinel_agent.llm.normalize import _normalize_report_payload
from sentinel_agent.llm.types import (
    LLMToolCall,
    LLMTurnResult,
    TriageContext,
    _coerce_tool_args_dict,
    _extract_json_block,
)
from sentinel_agent.mcp_client import MCPToolSpec

logger = logging.getLogger("sentinel.llm")


def _format_ollama_message(m: dict[str, Any]) -> dict[str, Any]:
    role = str(m.get("role", "user"))
    entry: dict[str, Any] = {"role": role, "content": str(m.get("content", ""))}
    if role == "assistant" and isinstance(m.get("tool_calls"), list):
        norm_calls = [
            {
                "type": "function",
                "function": {
                    "index": idx,
                    "name": str(tc.get("function", {}).get("name") or ""),
                    "arguments": _coerce_tool_args_dict(tc.get("function", {}).get("arguments")),
                },
            }
            for idx, tc in enumerate(m["tool_calls"])
        ]
        if norm_calls:
            entry["tool_calls"] = norm_calls
    elif role == "tool" and m.get("tool_name"):
        entry["tool_name"] = str(m["tool_name"])
    return entry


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
        formatted = [_format_ollama_message(m) for m in messages]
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

    async def _synthesize_json_report(
        self,
        messages: list[dict[str, Any]],
        options: dict[str, Any],
        context: TriageContext,
        p_tok: int,
        c_tok: int,
    ) -> LLMTurnResult:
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
            return await self._synthesize_json_report(messages, options, context, p_tok, c_tok)

        raise ValueError(f"Ollama ({self._model}) failed to emit valid IncidentReport JSON.")
