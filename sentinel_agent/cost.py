from __future__ import annotations

from dataclasses import dataclass

# USD prices per 1,000,000 tokens: (input_per_million, output_per_million)
MODEL_PRICING_PER_MILLION: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "mock-sentinel-v1": (0.15, 0.60),
    "qwen2.5:7b": (0.0, 0.0),
    "qwen2.5:14b": (0.0, 0.0),
    "qwen2.5:3b": (0.0, 0.0),
    "llama3.1:8b": (0.0, 0.0),
}

DEFAULT_PRICING: tuple[float, float] = (1.00, 3.00)


def estimate_tokens(text: str) -> int:
    """Rough deterministic token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def calculate_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    provider: str = "",
) -> float:
    """Compute USD inference cost for a given model and token counts ($0 for local Ollama)."""
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("Token counts must be non-negative.")
    if provider == "ollama":
        return 0.0
    in_rate, out_rate = MODEL_PRICING_PER_MILLION.get(model, DEFAULT_PRICING)
    cost = (prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate
    return round(cost, 8)


@dataclass
class CostTracker:
    """Accumulates token counts and USD spend across agent reasoning turns."""

    model: str
    provider: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_cost_usd: float = 0.0

    def add_usage(self, prompt_tokens: int, completion_tokens: int) -> float:
        """Record one LLM turn's token usage and return total cost."""
        self.prompt_tokens += max(0, prompt_tokens)
        self.completion_tokens += max(0, completion_tokens)
        self.total_cost_usd = calculate_cost_usd(
            self.model,
            self.prompt_tokens,
            self.completion_tokens,
            provider=self.provider,
        )
        return self.total_cost_usd
