from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from mcp_servers.repo_mcp.server import create_app as create_repo_mcp_app
from sentinel_agent.config import Settings
from sentinel_agent.integrations.github_pr import GitHubPRClient
from sentinel_agent.main import create_app
from sentinel_agent.mcp_client import MCPClientManager, MCPServerEndpoint
from sentinel_agent.remediation import (
    IsolatedWorktree,
    RemediationEngine,
    validate_typescript_commands,
    validate_typescript_patch_path,
)
from sentinel_agent.schemas import (
    IncidentRecord,
    IncidentReport,
    RemediationDecisionRequest,
    RemediationFileChange,
    RunnerFailureContext,
)
from sentinel_agent.store import IncidentStore


def _init_ts_repo(repo_dir: Path) -> str:
    """Create a real minimal Git-backed Node/TypeScript project testable via npm test/lint/build."""
    (repo_dir / "src" / "math").mkdir(parents=True)
    (repo_dir / "tests" / "math").mkdir(parents=True)
    (repo_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "sample-ts-app",
                "version": "1.0.0",
                "scripts": {
                    "test": (
                        "node -e \"const fs=require('fs');"
                        "const s=fs.readFileSync('src/math/add.ts','utf8');"
                        "if(!s.includes('a + b')){"
                        "console.error('- expected: return a + b\\n+ received: return a - b');"
                        'process.exit(1);}"'
                    ),
                    "lint": 'node -e "process.exit(0)"',
                    "build": (
                        "node -e \"const fs=require('fs');"
                        "const s=fs.readFileSync('src/math/add.ts','utf8');"
                        "if(s.includes('SYNTAX_BROKEN')){process.exit(2);}\""
                    ),
                },
            }
        ),
        encoding="utf-8",
    )
    (repo_dir / "src" / "math" / "add.ts").write_text(
        "export function sumPair(a: number, b: number): number {\n  return a - b;\n}\n",
        encoding="utf-8",
    )
    (repo_dir / "tests" / "math" / "add.test.ts").write_text(
        "import { sumPair } from '../../src/math/add';\nexpect(sumPair(2, 3)).toBe(5);\n",
        encoding="utf-8",
    )

    subprocess.run(["git", "-C", str(repo_dir), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "config", "user.email", "ci@sentinel.local"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_dir), "config", "user.name", "Sentinel CI"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "-C", str(repo_dir), "add", "."], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "commit", "-m", "introduce regression in sumPair"],
        check=True,
        capture_output=True,
    )
    return subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.mark.unit
@pytest.mark.security
def test_typescript_path_allowlist_and_command_allowlist(tmp_path: Path) -> None:
    for allowed in (
        "src/generators/pins.ts",
        "src/components/Button.tsx",
        "src/legacy/helper.js",
        "src/legacy/View.jsx",
        "tests/generators/pins.test.ts",
    ):
        resolved = validate_typescript_patch_path(tmp_path, allowed)
        assert resolved.is_relative_to(tmp_path.resolve())

    for forbidden in (
        "package.json",
        ".env",
        ".github/workflows/deploy.yml",
        "scripts/install.sh",
        "../outside.ts",
        ".git/config",
        "cert.pem",
    ):
        with pytest.raises((ValueError, PermissionError)):
            validate_typescript_patch_path(tmp_path, forbidden)

    cmds = validate_typescript_commands(["npm test", "npm run lint", "npm run build"])
    assert [c for c, _ in cmds] == [
        "npm test",
        "npm run lint",
        "npm run build",
    ]
    for disallowed in (
        "npm test && whoami",
        "npm run build; curl http://evil.local",
        "node -e 'process.exit(0)'",
        "npx vitest run",
        "bash -c 'rm -rf /'",
        "",
    ):
        with pytest.raises(ValueError, match="allowlist|required"):
            validate_typescript_commands([disallowed])


@pytest.mark.unit
@pytest.mark.security
def test_worktree_allows_namespaced_sentinel_repair_branch_and_blocks_protected(
    tmp_path: Path,
) -> None:
    _init_ts_repo(tmp_path)
    with IsolatedWorktree(tmp_path, "sentinel/repair/run-20261207") as wt:
        assert wt.branch_name == "sentinel/repair/run-20261207"
        assert (wt.path / "package.json").exists()

    for bad_branch in ("main", "master", "feature/fix", "sentinel/../main"):
        with pytest.raises(ValueError):
            IsolatedWorktree(tmp_path, bad_branch)


@pytest.mark.unit
@pytest.mark.security
def test_typescript_remediation_blocks_disallowed_commands_and_files(tmp_path: Path) -> None:
    _init_ts_repo(tmp_path)
    engine = RemediationEngine(repo_root=tmp_path, test_timeout_seconds=30.0)
    inc = IncidentRecord(
        incident_id="inc-ts-sec",
        fingerprint="fp-ts-sec",
        alert_name="TestFailure:vitest:tests/math/add.test.ts",
        service="sample-ts-app",
        status="awaiting_approval",
        source_type="test_runner",
        test_failure=RunnerFailureContext(
            runner="vitest",
            command="npm test",
            test_file="tests/math/add.test.ts",
            test_name="sumPair adds numbers",
            error_message="- return a + b\n+ return a - b",
        ),
        report=IncidentReport(
            incident_id="inc-ts-sec",
            root_cause_category="code_regression",
            severity="high",
            affected_service="sample-ts-app",
            title="Regression in src/math/add.ts",
            summary="sumPair subtracts instead of adding",
            root_cause_explanation="src/math/add.ts uses a - b instead of a + b.",
            confidence=0.95,
            cited_files=["src/math/add.ts", "tests/math/add.test.ts"],
            remediation_summary="Fix operator in src/math/add.ts",
            remediation_diff=(
                "--- a/src/math/add.ts\n+++ b/src/math/add.ts\n-  return a - b;\n+  return a + b;\n"
            ),
            recommended_action="apply_patch",
        ),
    )

    # Disallowed command must be rejected before execution
    with pytest.raises(ValueError, match="allowlist"):
        engine.validate_custom_patch(
            incident=inc,
            remediation_type="typescript_source",
            file_changes=[
                RemediationFileChange(
                    relative_path="src/math/add.ts",
                    content=(
                        "export function sumPair(a: number, b: number): number { return a + b; }\n"
                    ),
                )
            ],
            test_files=[],
            validation_commands=["npm test && echo pwned"],
        )

    # Non-TS file must be rejected even with clean content
    with pytest.raises(ValueError, match="only permits patching"):
        engine.validate_custom_patch(
            incident=inc,
            remediation_type="typescript_source",
            file_changes=[RemediationFileChange(relative_path="package.json", content="{}")],
            test_files=[],
        )

    # Valid TS remediation generates diff, passes npm test/lint/build in isolated worktree
    proposal = engine.propose_remediation(inc, requested_type="typescript_source")
    assert proposal.validation_passed is True, proposal.validation_output
    assert proposal.status == "pending_review"
    assert proposal.validated_commands == ["npm test", "npm run lint", "npm run build"]
    assert proposal.affected_files == ["src/math/add.ts"]
    assert "-  return a - b;" in proposal.unified_diff
    assert "+  return a + b;" in proposal.unified_diff
    # Ensure main working tree remained untouched
    assert "return a - b;" in (tmp_path / "src" / "math" / "add.ts").read_text(encoding="utf-8")


@pytest.mark.contract
async def test_test_failure_ingestion_investigation_remediation_and_draft_pr(
    tmp_path: Path,
) -> None:
    repo_dir = tmp_path / "ts_repo"
    commit_sha = _init_ts_repo(repo_dir)
    repo_app = create_repo_mcp_app(repo_root=repo_dir)

    def _mcp_factory() -> MCPClientManager:
        return MCPClientManager(
            endpoints=[
                MCPServerEndpoint(name="mcp-repo", url="http://testserver/mcp", app=repo_app)
            ],
            timeout_seconds=10.0,
        )

    settings = Settings(
        sentinel_db_path=str(tmp_path / "test_ingest.db"),
        repo_root=str(repo_dir),
        llm_provider="mock_replay",
        llm_model="mock-sentinel-v1",
        dedup_cooldown_seconds=60,
    )
    app = create_app(settings=settings, mcp_factory=_mcp_factory)
    async with app.router.lifespan_context(app):
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        async with client:
            resp = await client.post(
                "/webhooks/test-failure",
                json={
                    "service": "sample-ts-app",
                    "severity": "high",
                    "failure": {
                        "repo": "owner/sample-ts-app",
                        "branch": "sentinel/validation/run-1",
                        "commit_sha": commit_sha,
                        "runner": "vitest",
                        "command": "npm test",
                        "test_file": "tests/math/add.test.ts",
                        "test_name": "sumPair adds numbers",
                        "error_message": "- return a + b\n+ return a - b",
                        "raw_output": "- return a + b\n+ return a - b",
                        "exit_code": 1,
                        "source_hint": "src/math/add.ts",
                    },
                },
            )
            assert resp.status_code == 202, resp.text
            body = resp.json()
            assert body["source_type"] == "test_runner"
            inc_id = body["incident_id"]

            # Wait briefly for async investigation to finish
            detail: dict[str, Any] = {}
            for _ in range(50):
                get_resp = await client.get(f"/incidents/{inc_id}")
                detail = get_resp.json()["incident"]
                if detail["status"] in ("awaiting_approval", "failed"):
                    break
                await asyncio.sleep(0.05)

            assert detail["source_type"] == "test_runner"
            assert detail["alerts"] == []
            assert detail["status"] == "awaiting_approval"
            report = detail["report"]
            assert report["root_cause_category"] == "code_regression"
            assert report["cited_trace_ids"] == []
            assert "src/math/add.ts" in report["cited_files"]
            assert report["grounding_score"] == 1.0
            assert any(ev["kind"] == "test" for ev in report["evidence"])
            assert any(ev["kind"] == "commit" for ev in report["evidence"])

            rem_resp = await client.post(f"/incidents/{inc_id}/remediate")
            assert rem_resp.status_code == 200, rem_resp.text
            proposal = rem_resp.json()
            assert proposal["remediation_type"] == "typescript_source"
            assert proposal["validation_passed"] is True
            assert proposal["validated_commands"] == ["npm test", "npm run lint", "npm run build"]

            # Approve proposal before Draft PR creation
            store = IncidentStore(settings.effective_database_url)
            approved = store.decide_remediation(
                proposal["proposal_id"],
                RemediationDecisionRequest(
                    actor="sre-lead",
                    comment="Verified npm checks",
                    expected_proposal_hash=proposal["proposal_hash"],
                ),
                approved=True,
            )
            inc_obj = store.get_incident(inc_id)
            store.dispose()
            assert inc_obj is not None

            # Verify Draft PR client accepts custom sentinel/repair/<run-id> head branch
            seen_pr_payloads: list[dict[str, Any]] = []

            def _handler(request: httpx.Request) -> httpx.Response:
                url = str(request.url)
                if request.method == "GET" and "/git/ref/heads/" in url:
                    return httpx.Response(200, json={"object": {"sha": commit_sha}})
                if request.method == "GET" and "/git/commits/" in url:
                    return httpx.Response(200, json={"tree": {"sha": "tree-sha-1"}})
                if request.method == "POST" and url.endswith("/git/blobs"):
                    return httpx.Response(201, json={"sha": "blob-sha-1"})
                if request.method == "POST" and url.endswith("/git/trees"):
                    return httpx.Response(201, json={"sha": "new-tree-sha"})
                if request.method == "POST" and url.endswith("/git/commits"):
                    return httpx.Response(201, json={"sha": "fix-commit-sha"})
                if request.method == "POST" and url.endswith("/git/refs"):
                    return httpx.Response(201, json={"ref": "refs/heads/sentinel/repair/run-1"})
                if request.method == "POST" and url.endswith("/pulls"):
                    seen_pr_payloads.append(json.loads(request.content.decode("utf-8")))
                    return httpx.Response(
                        201,
                        json={
                            "number": 42,
                            "html_url": "https://github.com/owner/sample-ts-app/pull/42",
                            "draft": True,
                        },
                    )
                return httpx.Response(404)

            async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_gh:
                gh = GitHubPRClient(
                    token="ghp_test_token_only",
                    allowed_repos=["owner/sample-ts-app"],
                    require_approval_before_pr=True,
                    client=mock_gh,
                )
                pr = await gh.create_draft_pr(
                    incident=inc_obj,
                    proposal=approved,
                    repo="owner/sample-ts-app",
                    base_branch="sentinel/validation/run-1",
                    head_branch="sentinel/repair/run-1",
                    actor="sre-lead",
                )
                assert pr.branch == "sentinel/repair/run-1"
                assert pr.base_branch == "sentinel/validation/run-1"
                assert pr.pr_status == "draft"
                assert seen_pr_payloads[0]["draft"] is True
                assert seen_pr_payloads[0]["head"] == "sentinel/repair/run-1"
                assert seen_pr_payloads[0]["base"] == "sentinel/validation/run-1"
