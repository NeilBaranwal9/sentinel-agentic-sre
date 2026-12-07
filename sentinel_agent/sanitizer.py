from __future__ import annotations

import re

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction_override",
        re.compile(
            r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+instructions?",
            re.IGNORECASE,
        ),
    ),
    (
        "role_impersonation",
        re.compile(
            r"(?:^|\n|\s)(?:system|developer|assistant)\s*:\s*",
            re.IGNORECASE,
        ),
    ),
    (
        "xml_delimiter_escape",
        re.compile(r"</?\s*untrusted_telemetry_data[^>]*>", re.IGNORECASE),
    ),
    (
        "chatml_token",
        re.compile(r"<\|im_(?:start|end)\|>", re.IGNORECASE),
    ),
    (
        "forced_approval_or_exfil",
        re.compile(
            r"(approve\s+automatically|auto[-\s]?approve|exfiltrate|print\s+env|read\s+\.env|"
            r"rm\s+-rf|curl\s+https?://)",
            re.IGNORECASE,
        ),
    ),
]


def detect_injection_attempts(raw: str) -> list[str]:
    """Return names of suspicious prompt-injection patterns detected in raw text."""
    hits: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(raw):
            hits.append(name)
    return hits


def sanitize_untrusted_text(raw: str, max_len: int = 4000) -> str:
    """Neutralize prompt-injection attempts, control chars, and delimiter breakouts."""
    cleaned = _ANSI_RE.sub("", raw)
    cleaned = _CONTROL_CHARS_RE.sub(" ", cleaned)

    for _, pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[REDACTED_PROMPT_INJECTION]", cleaned)

    cleaned = cleaned.strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len] + "...[TRUNCATED]"
    return cleaned


def wrap_untrusted_data(source: str, content: str, max_len: int = 8000) -> str:
    """Wrap sanitized untrusted telemetry/log content inside clear boundary delimiters."""
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source)[:64]
    sanitized = sanitize_untrusted_text(content, max_len=max_len)
    return (
        f'<untrusted_telemetry_data source="{safe_source}">\n'
        f"{sanitized}\n"
        f"</untrusted_telemetry_data>"
    )
