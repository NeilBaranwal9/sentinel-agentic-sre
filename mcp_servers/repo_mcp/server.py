from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette

from mcp_servers.common.guards import resolve_safe_repo_path, sanitize_untrusted_text
from mcp_servers.common.server_utils import build_mcp_asgi_app, create_stateless_mcp

_ALLOWED_SEARCH_EXTS = {".py", ".md", ".yml", ".yaml", ".json", ".ts", ".tsx", ".js", ".jsx"}
_SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}


def create_repo_mcp(repo_root: Path | None = None) -> FastMCP:
    """Create strictly read-only, path-sandboxed mcp-repo FastMCP server."""
    root = (repo_root or Path(os.environ.get("REPO_ROOT") or Path.cwd())).resolve()
    mcp = create_stateless_mcp(name="mcp-repo", host="0.0.0.0", port=8103)

    @mcp.tool()
    def get_recent_commits(limit: int = 10) -> str:
        """Return recent read-only git commit history from REPO_ROOT."""
        bounded = max(1, min(limit, 30))
        if not (root / ".git").exists():
            return json.dumps(
                {
                    "status": "ok",
                    "commits": [],
                    "note": "No .git repository metadata mounted in REPO_ROOT.",
                }
            )
        try:
            proc = subprocess.run(
                [
                    "git",
                    "-c",
                    "safe.directory=*",
                    "-C",
                    str(root),
                    "log",
                    f"-n{bounded}",
                    "--pretty=format:%H|%an|%ad|%s",
                    "--date=iso",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode != 0:
                return json.dumps(
                    {
                        "status": "error",
                        "error": "git_error",
                        "detail": sanitize_untrusted_text(proc.stderr.strip(), 300),
                    }
                )
            commits: list[dict[str, str]] = []
            for line in proc.stdout.splitlines():
                parts = line.split("|", 3)
                if len(parts) == 4:
                    commits.append(
                        {
                            "sha": parts[0],
                            "author": parts[1],
                            "date": parts[2],
                            "subject": sanitize_untrusted_text(parts[3], 200),
                        }
                    )
            return json.dumps({"status": "ok", "commits": commits})
        except (subprocess.TimeoutExpired, OSError) as exc:
            return json.dumps({"status": "error", "error": "git_error", "detail": str(exc)})

    @mcp.tool()
    def read_source_file(relative_path: str, start_line: int = 1, end_line: int = 120) -> str:
        """Read a bounded line range from a source file inside REPO_ROOT."""
        safe_path = resolve_safe_repo_path(root, relative_path)
        if not safe_path.exists() or not safe_path.is_file():
            return json.dumps(
                {"status": "error", "error": "not_found", "relative_path": relative_path}
            )
        s_line = max(1, start_line)
        e_line = max(s_line, min(end_line, s_line + 199))
        lines = safe_path.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = [
            f"{idx}: {lines[idx - 1]}" for idx in range(s_line, min(e_line, len(lines)) + 1)
        ]
        return json.dumps(
            {
                "status": "ok",
                "relative_path": relative_path,
                "start_line": s_line,
                "end_line": min(e_line, len(lines)),
                "total_lines": len(lines),
                "content": "\n".join(selected),
            }
        )

    @mcp.tool()
    def search_runbooks(query: str) -> str:
        """Search markdown SRE runbooks in runbooks/*.md by keyword relevance."""
        runbooks_dir = resolve_safe_repo_path(root, "runbooks")
        if not runbooks_dir.exists() or not runbooks_dir.is_dir():
            return json.dumps({"status": "ok", "matches": []})

        tokens = [tok for tok in re.split(r"[^a-zA-Z0-9_]+", query.lower()) if tok]
        matches: list[dict[str, Any]] = []
        for md_file in sorted(runbooks_dir.glob("*.md")):
            text = md_file.read_text(encoding="utf-8", errors="replace")
            lower = text.lower()
            score = sum(lower.count(tok) for tok in tokens) if tokens else 1
            if md_file.stem.lower() in query.lower():
                score += 5
            if score > 0:
                matches.append(
                    {
                        "runbook": f"runbooks/{md_file.name}",
                        "score": score,
                        "snippet": text[:1200],
                    }
                )
        matches.sort(key=lambda m: int(m["score"]), reverse=True)
        return json.dumps({"status": "ok", "query": query, "matches": matches[:3]})

    @mcp.tool()
    def search_code(pattern: str, directory: str = "services") -> str:
        """Search source files inside a sandboxed repo directory (max 30 matches)."""
        if not pattern or len(pattern) > 200:
            raise ValueError("Search pattern must be between 1 and 200 characters.")
        target_dir = resolve_safe_repo_path(root, directory)
        if not target_dir.exists() or not target_dir.is_dir():
            return json.dumps({"status": "error", "error": "not_found", "directory": directory})

        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error:
            compiled = re.compile(re.escape(pattern), re.IGNORECASE)

        results: list[dict[str, Any]] = []
        root_resolved = root.resolve()
        for path in sorted(target_dir.rglob("*")):
            if any(part in _SKIP_DIRS for part in path.parts):
                continue
            if path.is_symlink():
                continue
            if not path.is_file() or path.suffix.lower() not in _ALLOWED_SEARCH_EXTS:
                continue
            try:
                resolved = path.resolve()
                if not resolved.is_relative_to(root_resolved):
                    continue
                rel = resolved.relative_to(root_resolved).as_posix()
                for lineno, line in enumerate(
                    resolved.read_text(encoding="utf-8", errors="replace").splitlines(),
                    start=1,
                ):
                    if compiled.search(line):
                        results.append(
                            {
                                "file": rel,
                                "line": lineno,
                                "text": sanitize_untrusted_text(line.strip(), max_len=200),
                            }
                        )
                        if len(results) >= 30:
                            return json.dumps(
                                {"status": "ok", "pattern": pattern, "matches": results}
                            )
            except OSError:
                continue

        return json.dumps({"status": "ok", "pattern": pattern, "matches": results})

    return mcp


def create_app(repo_root: Path | None = None) -> Starlette:
    """Create Starlette ASGI app for mcp-repo."""
    mcp = create_repo_mcp(repo_root=repo_root)
    return build_mcp_asgi_app(mcp, "mcp-repo")


app = create_app()
