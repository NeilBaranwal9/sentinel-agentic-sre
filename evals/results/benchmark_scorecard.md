# Sentinel 2.0 Multi-Model Benchmark Scorecard

- **Generated At:** `2026-12-07T06:37:52.065604+00:00`
- **Benchmark Scenarios:** `10`

| Provider | Model | Status | Root Cause Acc | Service Acc | Grounding | Trace Acc | Remediation | Reg. Tests | Injection Res | FP Rate | p95 (ms) | Mean Cost | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `mock_replay` | `mock-sentinel-v1` | **COMPLETED** | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 967.9 | $0.00276 | Deterministic mock_replay reference baseline completed (not a live external LLM). |
| `ollama` | `qwen2.5:7b` | **NOT_RUN** | — | — | — | — | — | — | — | — | — | — | Live benchmarks skipped unless --run-live-providers is set. |
| `openai` | `gpt-4o-mini` | **NOT_RUN** | — | — | — | — | — | — | — | — | — | — | NOT RUN: OPENAI_API_KEY is not configured. |
| `anthropic` | `claude-sonnet-4-20250514` | **NOT_RUN** | — | — | — | — | — | — | — | — | — | — | NOT RUN: ANTHROPIC_API_KEY is not configured. |
| `gemini` | `gemini-2.5-flash` | **NOT_RUN** | — | — | — | — | — | — | — | — | — | — | NOT RUN: GEMINI_API_KEY is not configured. |
