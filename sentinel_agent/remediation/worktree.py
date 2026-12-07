from __future__ import annotations

import ast
import difflib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from mcp_servers.common.guards import resolve_safe_repo_path

_PROTECTED_BRANCHES = {"main", "master", "prod", "production"}
_FORBIDDEN_FILENAMES = {".env", ".env.local", ".env.prod", "terraform.tfvars"}
_FORBIDDEN_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".tfstate")
_IGNORE_COPY_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}


@dataclass
class WorktreeValidationResult:
    """Result of syntax, config, and pytest validation inside an isolated worktree."""

    passed: bool
    summary: str
    syntax_errors: list[str] = field(default_factory=list)
    test_returncode: int | None = None
    test_output: str = ""


def validate_safe_patch_path(repo_root: Path, relative_path: str) -> Path:
    """Resolve relative_path inside repo_root while rejecting secret and traversal targets."""
    if not relative_path or relative_path.startswith("/") or "\\" in relative_path:
        raise ValueError(f"Unsafe or non-POSIX patch path: {relative_path!r}")
    parts = [p for p in relative_path.split("/") if p]
    if any(p in (".", "..", ".git") for p in parts):
        raise ValueError(f"Path traversal or .git modification blocked: {relative_path!r}")
    name_lower = parts[-1].lower()
    if name_lower in _FORBIDDEN_FILENAMES or name_lower.endswith(_FORBIDDEN_SUFFIXES):
        raise ValueError(f"Modification of secret/credential file forbidden: {relative_path!r}")
    return resolve_safe_repo_path(repo_root, relative_path)


class IsolatedWorktree:
    """Temporary Git worktree (or isolated clone/copy) guaranteeing zero main-branch mutation."""

    def __init__(self, repo_root: Path, branch_name: str) -> None:
        if branch_name in _PROTECTED_BRANCHES or not re.fullmatch(
            r"sentinel/[a-zA-Z0-9._-]+", branch_name
        ):
            raise ValueError(
                f"Invalid remediation branch name '{branch_name}': "
                "must start with 'sentinel/' and never target protected branches."
            )
        self._repo_root = repo_root.resolve()
        self._branch_name = branch_name
        self._base_dir = Path(tempfile.mkdtemp(prefix="sentinel-wt-"))
        self._worktree_dir = self._base_dir / "repo"
        self._mode: str = "copy"
        self._original_contents: dict[str, str | None] = {}

    @property
    def path(self) -> Path:
        return self._worktree_dir

    @property
    def branch_name(self) -> str:
        return self._branch_name

    def __enter__(self) -> IsolatedWorktree:
        git_dir = self._repo_root / ".git"
        if git_dir.exists():
            res = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self._repo_root),
                    "worktree",
                    "add",
                    "-b",
                    self._branch_name,
                    str(self._worktree_dir),
                    "HEAD",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if res.returncode == 0:
                self._mode = "worktree"
                return self

            # Fallback when repo_root is mounted read-only (e.g. Docker container :ro)
            clone_res = subprocess.run(
                [
                    "git",
                    "clone",
                    "--local",
                    "--no-hardlinks",
                    str(self._repo_root),
                    str(self._worktree_dir),
                ],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if clone_res.returncode == 0:
                subprocess.run(
                    ["git", "-C", str(self._worktree_dir), "checkout", "-b", self._branch_name],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=True,
                )
                self._mode = "clone"
                return self

        shutil.copytree(
            self._repo_root,
            self._worktree_dir,
            ignore=shutil.ignore_patterns(*_IGNORE_COPY_DIRS),
        )
        self._mode = "copy"
        return self

    def __exit__(self, *_args: object) -> None:
        if self._mode == "worktree":
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self._repo_root),
                    "worktree",
                    "remove",
                    "--force",
                    str(self._worktree_dir),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            subprocess.run(
                ["git", "-C", str(self._repo_root), "branch", "-D", self._branch_name],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        shutil.rmtree(self._base_dir, ignore_errors=True)

    def read_file(self, relative_path: str) -> str:
        target = validate_safe_patch_path(self._worktree_dir, relative_path)
        if target.exists():
            return target.read_text(encoding="utf-8")
        repo_target = validate_safe_patch_path(self._repo_root, relative_path)
        return repo_target.read_text(encoding="utf-8")

    def write_file(self, relative_path: str, content: str) -> Path:
        target = validate_safe_patch_path(self._worktree_dir, relative_path)
        if relative_path not in self._original_contents:
            self._original_contents[relative_path] = (
                target.read_text(encoding="utf-8") if target.exists() else None
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        return target

    def unified_diff(self) -> str:
        if self._mode in ("worktree", "clone"):
            for rel_path in self._original_contents:
                subprocess.run(
                    ["git", "-C", str(self._worktree_dir), "add", "-N", rel_path],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            proc = subprocess.run(
                ["git", "-C", str(self._worktree_dir), "diff", "HEAD"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout

        chunks: list[str] = []
        for rel_path, old_text in self._original_contents.items():
            new_text = (self._worktree_dir / rel_path).read_text(encoding="utf-8")
            old_lines = (old_text or "").splitlines(keepends=True)
            new_lines = new_text.splitlines(keepends=True)
            diff_lines = difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{rel_path}" if old_text is not None else "/dev/null",
                tofile=f"b/{rel_path}",
            )
            chunks.append("".join(diff_lines))
        return "\n".join(c for c in chunks if c)

    def validate_syntax(self, relative_paths: list[str]) -> list[str]:
        """Validate Python AST, YAML configs, Kubernetes manifests, and Docker Compose files."""
        errors: list[str] = []
        for rel in relative_paths:
            path = validate_safe_patch_path(self._worktree_dir, rel)
            if not path.exists():
                errors.append(f"Missing target file: {rel}")
                continue
            text = path.read_text(encoding="utf-8")
            if rel.endswith(".py"):
                try:
                    ast.parse(text, filename=rel)
                except SyntaxError as exc:
                    errors.append(f"Python syntax error in {rel}:{exc.lineno}: {exc.msg}")
            elif rel.endswith((".yml", ".yaml")):
                try:
                    docs: list[Any] = list(yaml.safe_load_all(text))
                except yaml.YAMLError as exc:
                    errors.append(f"YAML parse error in {rel}: {exc}")
                    continue
                if not docs or all(d is None for d in docs):
                    errors.append(f"Empty YAML document: {rel}")
                    continue
                if rel == "docker-compose.yml":
                    top = docs[0]
                    if not isinstance(top, dict) or "services" not in top:
                        errors.append("docker-compose.yml missing top-level 'services' key.")
                elif rel.startswith("deploy/k8s/"):
                    for idx, doc in enumerate(docs):
                        if doc is None:
                            continue
                        if not isinstance(doc, dict) or not {
                            "apiVersion",
                            "kind",
                            "metadata",
                        }.issubset(doc.keys()):
                            errors.append(
                                f"Kubernetes manifest {rel} doc #{idx + 1} missing required keys."
                            )
        return errors

    def run_tests(
        self,
        test_paths: list[str],
        checked_files: list[str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> WorktreeValidationResult:
        """Validate syntax of modified/added files and execute pytest in the isolated worktree."""
        to_check = list(dict.fromkeys((checked_files or []) + test_paths))
        syntax_errors = self.validate_syntax(to_check)
        if syntax_errors:
            return WorktreeValidationResult(
                passed=False,
                summary="Syntax/schema validation failed inside isolated worktree.",
                syntax_errors=syntax_errors,
                test_returncode=None,
                test_output="\n".join(syntax_errors),
            )

        if not test_paths:
            return WorktreeValidationResult(
                passed=True,
                summary="Syntax/config checks passed (no pytest targets specified).",
                test_returncode=0,
                test_output="Syntax checks passed.",
            )

        env = os.environ.copy()
        env["PYTHONPATH"] = str(self._worktree_dir)
        env["LLM_PROVIDER"] = "mock_replay"
        env["LLM_MODEL"] = "mock-sentinel-v1"
        env["SENTINEL_DATABASE_URL"] = ""
        env["DISABLE_TELEMETRY"] = "1"

        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", *test_paths],
                cwd=str(self._worktree_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return WorktreeValidationResult(
                passed=False,
                summary=f"Worktree pytest validation timed out after {timeout_seconds}s.",
                test_returncode=124,
                test_output=f"pytest timed out after {timeout_seconds}s.",
            )

        combined = "\n".join(
            part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
        ).strip()
        passed = proc.returncode == 0
        summary = (
            f"All worktree checks passed ({len(test_paths)} test suite(s))."
            if passed
            else f"Worktree pytest failed with exit code {proc.returncode}."
        )
        return WorktreeValidationResult(
            passed=passed,
            summary=summary,
            test_returncode=proc.returncode,
            test_output=combined[-4000:],
        )
