from __future__ import annotations

import os

from sentinel_agent.config import Settings
from sentinel_agent.llm import (
    _REMEDIATION_TEMPLATES,
    _VALID_ACTIONS,
    _VALID_CATEGORIES,
    _VALID_EVIDENCE_KINDS,
    _VALID_SEVERITIES,
    AnthropicProvider,
    GeminiProvider,
    LLMProvider,
    LLMToolCall,
    LLMTurnResult,
    MockReplayProvider,
    ObservedToolCall,
    OllamaProvider,
    OpenAIProvider,
    TriageContext,
    _coerce_tool_args_dict,
    _extract_json_block,
    _normalize_report_payload,
    _parse_json_safe,
    _to_anthropic_messages,
    _to_gemini_contents,
    _to_openai_messages,
    _to_openai_tools,
)

__all__ = [
    "AnthropicProvider",
    "GeminiProvider",
    "LLMProvider",
    "LLMToolCall",
    "LLMTurnResult",
    "MockReplayProvider",
    "ObservedToolCall",
    "OllamaProvider",
    "OpenAIProvider",
    "TriageContext",
    "_REMEDIATION_TEMPLATES",
    "_VALID_ACTIONS",
    "_VALID_CATEGORIES",
    "_VALID_EVIDENCE_KINDS",
    "_VALID_SEVERITIES",
    "_coerce_tool_args_dict",
    "_extract_json_block",
    "_normalize_report_payload",
    "_parse_json_safe",
    "_to_anthropic_messages",
    "_to_gemini_contents",
    "_to_openai_messages",
    "_to_openai_tools",
    "build_llm_provider",
]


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
