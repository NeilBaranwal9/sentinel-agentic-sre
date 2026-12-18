from __future__ import annotations

import json
from typing import Any

import httpx

from sentinel_agent.llm.types import (
    LLMToolCall,
    LLMTurnResult,
    TriageContext,
    _coerce_tool_args_dict,
    _extract_json_block,
)
from sentinel_agent.mcp_client import MCPToolSpec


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


def _openai_assistant_msg(m: dict[str, Any]) -> dict[str, Any]:
    tool_calls_out: list[dict[str, Any]] = []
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
    return {
        "role": "assistant",
        "content": str(m.get("content") or "") or None,
        "tool_calls": tool_calls_out,
    }


def _to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            formatted.append(_openai_assistant_msg(m))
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


def _anthropic_assistant_msg(m: dict[str, Any]) -> dict[str, Any] | None:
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
    return {"role": "assistant", "content": blocks} if blocks else None


def _to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "system":
            continue
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            assistant_msg = _anthropic_assistant_msg(m)
            if assistant_msg is not None:
                out.append(assistant_msg)
            continue
        if role == "tool":
            result_block = {
                "type": "tool_result",
                "tool_use_id": str(m.get("tool_call_id") or "call_1"),
                "content": str(m.get("content", "")),
            }
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(result_block)
            else:
                out.append({"role": "user", "content": [result_block]})
            continue
        out.append(
            {
                "role": "assistant" if role == "assistant" else "user",
                "content": str(m.get("content", "")),
            }
        )
    return out


def _gemini_assistant_content(m: dict[str, Any]) -> dict[str, Any] | None:
    parts: list[dict[str, Any]] = [
        {
            "functionCall": {
                "name": str(tc.get("function", {}).get("name") or ""),
                "args": _coerce_tool_args_dict(tc.get("function", {}).get("arguments")),
            }
        }
        for tc in m["tool_calls"]
    ]
    return {"role": "model", "parts": parts} if parts else None


def _to_gemini_contents(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role", "user"))
        if role == "system":
            continue
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            entry = _gemini_assistant_content(m)
            if entry is not None:
                contents.append(entry)
            continue
        if role == "tool":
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
            continue
        contents.append(
            {
                "role": "model" if role == "assistant" else "user",
                "parts": [{"text": str(m.get("content", ""))}],
            }
        )
    return contents


async def _post_json(
    url: str,
    *,
    json_payload: dict[str, Any],
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, params=params, json=json_payload)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data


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

        data = await _post_json(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json_payload=payload,
        )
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
        payload: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 2048,
            "system": "\n\n".join(system_msgs),
            "messages": _to_anthropic_messages(messages),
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

        data = await _post_json(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
            },
            json_payload=payload,
        )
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
        payload: dict[str, Any] = {
            "contents": _to_gemini_contents(messages),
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
        data = await _post_json(
            endpoint,
            params={"key": self._api_key},
            json_payload=payload,
        )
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
