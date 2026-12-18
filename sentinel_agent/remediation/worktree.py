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
_GITHUB_URL_RE = re.compile(
    r"^(?:https://github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_SHELL_META_RE = re.compile(r"[;&|$`<>!\r\n]")


def validate_github_repo_url(raw_url: str) -> str:
    """Validate and normalize a GitHub repository URL or owner/repo slug safely."""
    cleaned = raw_url.strip()
    if not cleaned or _SHELL_META_RE.search(cleaned):
        raise ValueError(f"Unsafe or malformed repository URL: {raw_url!r}")
    match = _GITHUB_URL_RE.fullmatch(cleaned)
    if not match:
        raise ValueError(
            "Repository URL must match 'https://github.com/<owner>/<repo>' or '<owner>/<repo>'."
        )
    owner, repo = match.group(1), match.group(2)
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ValueError(f"Unsafe path segments in repository identifier: {raw_url!r}")
    return f"https://github.com/{owner}/{repo}.git"


def _resolve_local_repo_dir(repo_path: str) -> tuple[Path, Path | None]:
    cleaned = repo_path.strip()
    if "\x00" in cleaned or _SHELL_META_RE.search(cleaned):
        raise ValueError(f"Unsafe characters in repo_path: {repo_path!r}")
    resolved = Path(cleaned).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(f"Target repo_path does not exist or is not a directory: {cleaned!r}")
    return resolved, None


def _shallow_clone_repo(repo_url: str, timeout_seconds: float) -> tuple[Path, Path | None]:
    git_url = validate_github_repo_url(repo_url)
    temp_parent = Path(tempfile.mkdtemp(prefix="sentinel-repo-"))
    clone_dir = temp_parent / "repo"
    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", git_url, str(clone_dir)],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except Exception:
        shutil.rmtree(temp_parent, ignore_errors=True)
        raise
    if proc.returncode != 0 or not clone_dir.exists():
        shutil.rmtree(temp_parent, ignore_errors=True)
        detail = (proc.stderr or proc.stdout).strip() or "git clone failed"
        raise ValueError(f"Failed cloning repository '{git_url}': {detail}")
    return clone_dir, temp_parent


def resolve_target_repo_path(
    default_root: Path,
    *,
    repo_path: str | None = None,
    repo_url: str | None = None,
    timeout_seconds: float = 30.0,
) -> tuple[Path, Path | None]:
    """Resolve a validated local repo path or shallow-clone a GitHub repository safely."""
    if repo_path and repo_path.strip():
        return _resolve_local_repo_dir(repo_path)
    if repo_url and repo_url.strip():
        return _shallow_clone_repo(repo_url, timeout_seconds)
    return default_root.resolve(), None


ALLOWED_TYPESCRIPT_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx")
ALLOWED_TYPESCRIPT_COMMANDS: dict[str, tuple[str, ...]] = {
    "npm test": ("npm", "test"),
    "npm run lint": ("npm", "run", "lint"),
    "npm run build": ("npm", "run", "build"),
}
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


def validate_typescript_patch_path(repo_root: Path, relative_path: str) -> Path:
    """Restrict TypeScript/JS patches strictly to safe .ts/.tsx/.js/.jsx source or test files."""
    resolved = validate_safe_patch_path(repo_root, relative_path)
    if Path(relative_path).suffix.lower() not in ALLOWED_TYPESCRIPT_EXTENSIONS:
        raise ValueError(
            "TypeScript remediation only permits patching "
            f"{', '.join(ALLOWED_TYPESCRIPT_EXTENSIONS)} files: {relative_path!r}"
        )
    return resolved


def validate_typescript_commands(commands: list[str] | None) -> list[tuple[str, tuple[str, ...]]]:
    """Validate requested validation commands strictly against ALLOWED_TYPESCRIPT_COMMANDS."""
    requested = commands if commands is not None else ["npm test", "npm run lint", "npm run build"]
    if not requested:
        raise ValueError("At least one allowlisted TypeScript validation command is required.")
    resolved: list[tuple[str, tuple[str, ...]]] = []
    for raw in requested:
        cleaned = raw.strip()
        spec = ALLOWED_TYPESCRIPT_COMMANDS.get(cleaned)
        if spec is None:
            raise ValueError(
                f"Command '{raw}' rejected by TypeScript remediation allowlist. "
                f"Allowed commands: {sorted(ALLOWED_TYPESCRIPT_COMMANDS)}"
            )
        resolved.append((cleaned, spec))
    return resolved


class IsolatedWorktree:
    """Temporary Git worktree (or isolated clone/copy) guaranteeing zero main-branch mutation."""

    def __init__(self, repo_root: Path, branch_name: str) -> None:
        if (
            branch_name in _PROTECTED_BRANCHES
            or ".." in branch_name
            or any(seg in {"", ".", ".."} for seg in branch_name.split("/"))
            or not re.fullmatch(r"sentinel/[a-zA-Z0-9._-]+(?:/[a-zA-Z0-9._-]+)*", branch_name)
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

    def _git_diff_tracked(self) -> str | None:
        if self._original_contents:
            subprocess.run(
                ["git", "-C", str(self._worktree_dir), "add", "-N", "--", *self._original_contents],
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
        return None

    def unified_diff(self) -> str:
        if self._mode in ("worktree", "clone"):
            git_diff = self._git_diff_tracked()
            if git_diff is not None:
                return git_diff

        chunks = [
            "".join(
                difflib.unified_diff(
                    (old_text or "").splitlines(keepends=True),
                    (self._worktree_dir / rel_path)
                    .read_text(encoding="utf-8")
                    .splitlines(keepends=True),
                    fromfile=f"a/{rel_path}" if old_text is not None else "/dev/null",
                    tofile=f"b/{rel_path}",
                )
            )
            for rel_path, old_text in self._original_contents.items()
        ]
        return "\n".join(c for c in chunks if c)

    @staticmethod
    def _validate_yaml_text(rel: str, text: str) -> list[str]:
        try:
            docs: list[Any] = list(yaml.safe_load_all(text))
        except yaml.YAMLError as exc:
            return [f"YAML parse error in {rel}: {exc}"]
        if not docs or all(d is None for d in docs):
            return [f"Empty YAML document: {rel}"]
        if rel == "docker-compose.yml":
            top = docs[0]
            if not isinstance(top, dict) or "services" not in top:
                return ["docker-compose.yml missing top-level 'services' key."]
            return []
        if not rel.startswith("deploy/k8s/"):
            return []
        required = {"apiVersion", "kind", "metadata"}
        return [
            f"Kubernetes manifest {rel} doc #{idx + 1} missing required keys."
            for idx, doc in enumerate(docs)
            if doc is not None and (not isinstance(doc, dict) or not required.issubset(doc.keys()))
        ]

    @staticmethod
    def _validate_single_file_syntax(worktree_dir: Path, rel: str) -> list[str]:
        path = validate_safe_patch_path(worktree_dir, rel)
        if not path.exists():
            return [f"Missing target file: {rel}"]
        text = path.read_text(encoding="utf-8")
        if rel.endswith(".py"):
            try:
                ast.parse(text, filename=rel)
            except SyntaxError as exc:
                return [f"Python syntax error in {rel}:{exc.lineno}: {exc.msg}"]
            return []
        if rel.endswith((".yml", ".yaml")):
            return IsolatedWorktree._validate_yaml_text(rel, text)
        if rel.endswith(ALLOWED_TYPESCRIPT_EXTENSIONS) and ("\x00" in text or not text.strip()):
            return [f"Invalid or empty TypeScript/JS file: {rel}"]
        return []

    def validate_syntax(self, relative_paths: list[str]) -> list[str]:
        """Validate Python AST, YAML configs, Kubernetes manifests, and Docker Compose files."""
        errors: list[str] = []
        for rel in relative_paths:
            errors.extend(self._validate_single_file_syntax(self._worktree_dir, rel))
        return errors

    def _attach_node_modules(self) -> Path | None:
        repo_nm = self._repo_root / "node_modules"
        wt_nm = self._worktree_dir / "node_modules"
        if not repo_nm.exists() or wt_nm.exists():
            return None
        if os.name == "nt":
            proc = subprocess.run(
                ["cmd.exe", "/c", "mklink", "/J", str(wt_nm), str(repo_nm)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and wt_nm.exists():
                return wt_nm
            return None
        os.symlink(repo_nm, wt_nm, target_is_directory=True)
        return wt_nm

    @staticmethod
    def _detach_node_modules(link_path: Path | None) -> None:
        if link_path is None or not link_path.exists():
            return
        if os.name == "nt":
            subprocess.run(
                ["cmd.exe", "/c", "rmdir", str(link_path)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        else:
            link_path.unlink(missing_ok=True)

    def _run_npm_check_sequence(
        self,
        npm_exe: str,
        command_specs: list[tuple[str, tuple[str, ...]]],
        timeout_seconds: float,
    ) -> WorktreeValidationResult:
        env = {**os.environ, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0"}
        outputs: list[str] = []
        linked_nm = self._attach_node_modules()
        try:
            for cmd_label, argv in command_specs:
                failure = self._run_single_npm_command(
                    npm_exe, cmd_label, argv, env, timeout_seconds, outputs
                )
                if failure is not None:
                    return failure
        finally:
            self._detach_node_modules(linked_nm)
        return WorktreeValidationResult(
            passed=True,
            summary=(
                "All allowlisted TypeScript checks passed: "
                + ", ".join(label for label, _ in command_specs)
            ),
            test_returncode=0,
            test_output="\n\n".join(outputs)[-4000:],
        )

    def _run_single_npm_command(
        self,
        npm_exe: str,
        cmd_label: str,
        argv: tuple[str, ...],
        env: dict[str, str],
        timeout_seconds: float,
        outputs: list[str],
    ) -> WorktreeValidationResult | None:
        try:
            proc = subprocess.run(
                [npm_exe, *argv[1:]],
                cwd=str(self._worktree_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return WorktreeValidationResult(
                passed=False,
                summary=f"Worktree command '{cmd_label}' timed out after {timeout_seconds}s.",
                test_returncode=124,
                test_output="\n".join([*outputs, f"{cmd_label} timed out."])[-4000:],
            )
        combined = "\n".join(p for p in (proc.stdout.strip(), proc.stderr.strip()) if p).strip()
        outputs.append(f"$ {cmd_label} (exit={proc.returncode})\n{combined}")
        if proc.returncode == 0:
            return None
        return WorktreeValidationResult(
            passed=False,
            summary=f"Worktree command '{cmd_label}' failed with exit {proc.returncode}.",
            test_returncode=proc.returncode,
            test_output="\n\n".join(outputs)[-4000:],
        )

    def run_typescript_checks(
        self,
        commands: list[str] | None = None,
        checked_files: list[str] | None = None,
        timeout_seconds: float = 120.0,
    ) -> WorktreeValidationResult:
        """Execute strictly allowlisted npm checks inside the isolated worktree."""
        command_specs = validate_typescript_commands(commands)
        syntax_errors = self.validate_syntax(list(dict.fromkeys(checked_files or [])))
        if syntax_errors:
            return WorktreeValidationResult(
                passed=False,
                summary="TypeScript syntax/file check failed inside isolated worktree.",
                syntax_errors=syntax_errors,
                test_returncode=None,
                test_output="\n".join(syntax_errors),
            )
        if not (self._worktree_dir / "package.json").exists():
            return WorktreeValidationResult(
                passed=False,
                summary="package.json not found in isolated worktree.",
                test_returncode=2,
                test_output="Missing package.json for TypeScript validation.",
            )
        npm_exe = shutil.which("npm")
        if not npm_exe:
            return WorktreeValidationResult(
                passed=False,
                summary="npm executable not found on PATH.",
                test_returncode=127,
                test_output="npm executable unavailable for TypeScript checks.",
            )
        return self._run_npm_check_sequence(npm_exe, command_specs, timeout_seconds)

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
