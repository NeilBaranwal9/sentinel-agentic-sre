from __future__ import annotations

import re
from pathlib import Path

_UNBOUNDED_PROMQL_PATTERNS = [
    re.compile(r"\{\s*\}"),
    re.compile(r"__name__\s*=~\s*[\"']\.\+[\"']"),
    re.compile(r"__name__\s*=~\s*[\"']\.\*[\"']"),
    re.compile(r"^[a-zA-Z0-9_:]+\{\s*[a-zA-Z_][a-zA-Z0-9_]*\s*=~\s*[\"']\.\*[\"']\s*\}$"),
    re.compile(r"^\{\s*[a-zA-Z_][a-zA-Z0-9_]*\s*=~\s*[\"']\.\*[\"']\s*\}$"),
]

_FORBIDDEN_FILE_NAMES = {
    ".env",
    ".env.local",
    ".env.prod",
    ".env.production",
    ".git",
    "id_rsa",
    "id_ed25519",
    "credentials",
}

_FORBIDDEN_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".tfstate", ".backup")


def validate_promql(promql: str) -> str:
    """Validate PromQL query against unbounded selector and size abuse."""
    cleaned = promql.strip()
    if not cleaned:
        raise ValueError("PromQL query must not be empty.")
    if len(cleaned) > 1000:
        raise ValueError("PromQL query exceeds maximum allowed length (1000 chars).")
    for pattern in _UNBOUNDED_PROMQL_PATTERNS:
        if pattern.search(cleaned):
            raise ValueError(
                "Rejected unbounded PromQL selector. "
                "Specify a concrete metric name or label matchers."
            )
    return cleaned


def validate_service_name(service: str) -> str:
    """Ensure service identifier contains only safe label characters."""
    cleaned = service.strip()
    if not cleaned or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", cleaned):
        raise ValueError(f"Invalid service identifier: {service!r}")
    return cleaned


def validate_trace_id(trace_id: str) -> str:
    """Ensure trace_id is a valid hex trace identifier."""
    cleaned = trace_id.strip()
    if not cleaned or not re.fullmatch(r"[0-9a-fA-F]{8,64}", cleaned):
        raise ValueError(f"Invalid trace_id: {trace_id!r}")
    return cleaned


def resolve_safe_repo_path(repo_root: Path, relative_path: str) -> Path:
    """Resolve relative_path inside repo_root while blocking traversal, symlinks, and secrets."""
    if not relative_path or "\x00" in relative_path:
        raise PermissionError("Invalid or empty path.")

    normalized = relative_path.replace("\\", "/").strip()
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise PermissionError(f"Absolute paths are forbidden: {relative_path}")

    parts = [part for part in normalized.split("/") if part]
    if ".." in parts:
        raise PermissionError(f"Path traversal ('..') is forbidden: {relative_path}")

    for part in parts:
        lower = part.lower()
        if (
            lower in _FORBIDDEN_FILE_NAMES
            or lower.startswith(".env.")
            or lower.endswith(_FORBIDDEN_SUFFIXES)
        ):
            raise PermissionError(f"Access to sensitive or hidden path '{part}' is forbidden.")

    root_resolved = repo_root.resolve()
    candidate = (root_resolved / Path(*parts)) if parts else root_resolved

    # Walk parents to detect symlinks escaping root before full resolution
    check_path = candidate
    while True:
        if check_path.is_symlink():
            target = check_path.resolve()
            if not target.is_relative_to(root_resolved):
                raise PermissionError(f"Symlink escapes repository root: {relative_path}")
        if check_path == root_resolved or check_path.parent == check_path:
            break
        check_path = check_path.parent

    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(root_resolved):
        raise PermissionError(f"Resolved path escapes repository root: {relative_path}")
    return resolved


def sanitize_untrusted_text(value: str, max_len: int = 400) -> str:
    """Strip control characters and truncate untrusted telemetry strings."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", value)
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned
