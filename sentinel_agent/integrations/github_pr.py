from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from sentinel_agent.config import Settings
from sentinel_agent.sanitizer import redact_secrets
from sentinel_agent.schemas import GitHubPRRecord, IncidentRecord, RemediationProposal

logger = logging.getLogger("sentinel.github")

_PROTECTED_BRANCH_PATTERNS = (
    re.compile(r"^(main|master|prod|production)$", re.IGNORECASE),
    re.compile(r"^release/.*$", re.IGNORECASE),
)
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass
class GitHubAppCredentials:
    app_id: str
    private_key: str
    installation_id: str


def _is_protected_branch(branch: str) -> bool:
    return any(p.match(branch.strip()) for p in _PROTECTED_BRANCH_PATTERNS)


class GitHubPRClient:
    """Secure GitHub REST/App client for creating branch-isolated Draft Pull Requests."""

    def __init__(
        self,
        *,
        api_base_url: str = "https://api.github.com",
        token: str = "",
        app_credentials: GitHubAppCredentials | None = None,
        allowed_repos: list[str] | None = None,
        default_base_branch: str = "main",
        require_approval_before_pr: bool = True,
        jaeger_ui_base_url: str = "http://localhost:16686",
        dashboard_base_url: str = "http://localhost:3000",
        secrets_to_redact: list[str] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_base = api_base_url.rstrip("/")
        self._token = token.strip()
        self._app_creds = app_credentials
        self._allowed_repos = [r.strip() for r in (allowed_repos or []) if r.strip()]
        self._default_base_branch = default_base_branch
        self._require_approval = require_approval_before_pr
        self._jaeger_base = jaeger_ui_base_url.rstrip("/")
        self._dashboard_base = dashboard_base_url.rstrip("/")
        self._secrets = list(secrets_to_redact or [])
        if self._token:
            self._secrets.append(self._token)
        if self._app_creds and self._app_creds.private_key:
            self._secrets.append(self._app_creds.private_key)
        self._injected_client = client

    @property
    def is_configured(self) -> bool:
        return bool(self._token) or (
            self._app_creds is not None
            and bool(self._app_creds.app_id)
            and bool(self._app_creds.private_key)
            and bool(self._app_creds.installation_id)
        )

    @property
    def auth_mode(self) -> str:
        if self._app_creds and self._app_creds.app_id:
            return "github_app"
        if self._token:
            return "pat_token"
        return "unconfigured"

    def _validate_policy(
        self,
        repo: str,
        base_branch: str,
        fix_branch: str,
        proposal: RemediationProposal,
    ) -> None:
        if not _REPO_SLUG_RE.match(repo):
            raise ValueError(f"Invalid GitHub repository slug: {repo!r}")
        if self._allowed_repos and repo not in self._allowed_repos:
            raise PermissionError(f"Repository '{repo}' is not in GITHUB_ALLOWED_REPOS allowlist.")
        if _is_protected_branch(fix_branch) or ".." in fix_branch:
            raise PermissionError(
                f"Refusing direct push to protected/unsafe branch '{fix_branch}'."
            )
        if not fix_branch.startswith("sentinel/"):
            raise PermissionError(
                f"Incident branch '{fix_branch}' must remain under 'sentinel/' namespace."
            )
        if not proposal.validation_passed:
            raise PermissionError(
                "Cannot open GitHub Draft PR: remediation validation tests have not passed."
            )
        if self._require_approval and proposal.status not in ("approved", "pr_opened"):
            raise PermissionError(
                "Human approval is required before creating a GitHub Draft PR "
                f"(current proposal status: '{proposal.status}')."
            )
        if not base_branch.strip():
            raise ValueError("Target base_branch must not be empty.")

    async def _resolve_bearer_token(self, client: httpx.AsyncClient) -> str:
        if self._app_creds and self._app_creds.app_id:
            now = int(time.time())
            app_jwt = jwt.encode(
                {"iat": now - 60, "exp": now + 540, "iss": self._app_creds.app_id},
                self._app_creds.private_key,
                algorithm="RS256",
            )
            resp = await client.post(
                f"{self._api_base}/app/installations/{self._app_creds.installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github+json",
                },
            )
            resp.raise_for_status()
            token = str(resp.json()["token"])
            self._secrets.append(token)
            return token
        if self._token:
            return self._token
        raise RuntimeError("GitHub credentials not configured (set GITHUB_TOKEN or GITHUB_APP_*).")

    def _build_pr_body(self, incident: IncidentRecord, proposal: RemediationProposal) -> str:
        report = incident.report
        trace_links = [
            f"- `{tid}`: {self._jaeger_base}/trace/{tid}"
            for tid in (report.cited_trace_ids if report else [])
        ]
        evidence_lines = [
            f"- **[{ev.kind}]** `{ev.source}` (`{ev.reference}`): {ev.summary}"
            for ev in (report.evidence if report else [])
        ]
        files_list = "\n".join(f"- `{p}`" for p in proposal.affected_files) or "- None"
        tests_list = "\n".join(f"- `{t}`" for t in proposal.tests_added) or "- None"
        diff_excerpt = proposal.unified_diff[:3000]
        val_excerpt = proposal.validation_output[:1000]

        return (
            f"## Sentinel Autonomous Incident Fix (`{incident.incident_id}`)\n\n"
            f"- **Service:** `{incident.service}`\n"
            f"- **Root Cause Category:** `{report.root_cause_category if report else 'unknown'}`\n"
            f"- **Remediation Type:** `{proposal.remediation_type}`\n"
            f"- **Proposal Digest (`SHA-256`):** `{proposal.proposal_hash}`\n"
            f"- **Approved By:** `{proposal.approved_by or 'policy-bypassed'}`\n"
            f"- **Dashboard:** {self._dashboard_base}?incident={incident.incident_id}\n\n"
            f"### Root Cause\n{proposal.root_cause}\n\n"
            f"### Supporting Evidence\n"
            + ("\n".join(evidence_lines) if evidence_lines else "- Telemetry verified.")
            + "\n\n### Trace Links\n"
            + ("\n".join(trace_links) if trace_links else "- None cited")
            + f"\n\n### Affected Files\n{files_list}\n\n"
            f"### Regression Tests Added\n{tests_list}\n\n"
            f"### Validation Result (`passed={proposal.validation_passed}`)\n"
            f"```text\n{val_excerpt}\n```\n\n"
            f"### Diff Summary\n```diff\n{diff_excerpt}\n```\n\n"
            f"### Risk & Rollback\n"
            f"- **Risk:** {proposal.risk_assessment}\n"
            f"- **Rollback:** {proposal.rollback_strategy}\n\n"
            f"> **Safety Notice:** Opened strictly as a **DRAFT PR** for human code review. "
            f"Never auto-merged.\n"
        )

    async def create_draft_pr(
        self,
        *,
        incident: IncidentRecord,
        proposal: RemediationProposal,
        repo: str,
        base_branch: str | None = None,
        head_branch: str | None = None,
        actor: str = "sre-operator",
    ) -> GitHubPRRecord:
        """Create an isolated fix branch, commit validated changes, and open a DRAFT PR."""
        target_base = (base_branch or self._default_base_branch).strip()
        fix_branch = (
            head_branch.strip()
            if head_branch and head_branch.strip()
            else f"sentinel/fix-{incident.incident_id}-{proposal.proposal_id[-6:]}"
        )
        self._validate_policy(repo, target_base, fix_branch, proposal)

        if not self.is_configured:
            raise RuntimeError(
                "GitHub credentials not configured (set GITHUB_TOKEN or GITHUB_APP_*)."
            )

        async def _execute(client: httpx.AsyncClient) -> GitHubPRRecord:
            token = await self._resolve_bearer_token(client)
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            # 1. Resolve base branch ref -> base commit -> base tree
            ref_resp = await client.get(
                f"{self._api_base}/repos/{repo}/git/ref/heads/{target_base}",
                headers=headers,
            )
            ref_resp.raise_for_status()
            base_sha = str(ref_resp.json()["object"]["sha"])

            commit_resp = await client.get(
                f"{self._api_base}/repos/{repo}/git/commits/{base_sha}",
                headers=headers,
            )
            commit_resp.raise_for_status()
            base_tree_sha = str(commit_resp.json()["tree"]["sha"])

            # 2. Create blobs for patched files & regression tests
            tree_entries: list[dict[str, str]] = []
            for fc in [*proposal.file_changes, *proposal.test_files]:
                blob_resp = await client.post(
                    f"{self._api_base}/repos/{repo}/git/blobs",
                    headers=headers,
                    json={"content": fc.content, "encoding": "utf-8"},
                )
                blob_resp.raise_for_status()
                tree_entries.append(
                    {
                        "path": fc.relative_path,
                        "mode": "100644",
                        "type": "blob",
                        "sha": str(blob_resp.json()["sha"]),
                    }
                )

            # 3. Create tree and descriptive commit
            tree_resp = await client.post(
                f"{self._api_base}/repos/{repo}/git/trees",
                headers=headers,
                json={"base_tree": base_tree_sha, "tree": tree_entries},
            )
            tree_resp.raise_for_status()
            new_tree_sha = str(tree_resp.json()["sha"])

            cat = incident.report.root_cause_category if incident.report else "incident"
            commit_msg = (
                f"fix(sentinel): remediate {cat} on {incident.service} ({incident.incident_id})\n\n"
                f"Remediation-Type: {proposal.remediation_type}\n"
                f"Proposal-ID: {proposal.proposal_id}\n"
                f"Proposal-SHA256: {proposal.proposal_hash}\n"
                f"Approved-By: {proposal.approved_by or actor}\n"
            )
            new_commit_resp = await client.post(
                f"{self._api_base}/repos/{repo}/git/commits",
                headers=headers,
                json={
                    "message": commit_msg,
                    "tree": new_tree_sha,
                    "parents": [base_sha],
                },
            )
            new_commit_resp.raise_for_status()
            commit_sha = str(new_commit_resp.json()["sha"])

            # 4. Create isolated sentinel/* branch (never push directly to protected branches)
            create_ref_resp = await client.post(
                f"{self._api_base}/repos/{repo}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{fix_branch}", "sha": commit_sha},
            )
            if create_ref_resp.status_code == 422:
                patch_ref_resp = await client.patch(
                    f"{self._api_base}/repos/{repo}/git/refs/heads/{fix_branch}",
                    headers=headers,
                    json={"sha": commit_sha, "force": False},
                )
                patch_ref_resp.raise_for_status()
            else:
                create_ref_resp.raise_for_status()

            # 5. Open DRAFT PR cleanly (never auto-merged)
            pr_payload: dict[str, Any] = {
                "title": (
                    f"[Sentinel][DRAFT] Fix {cat} on {incident.service} ({incident.incident_id})"
                ),
                "head": fix_branch,
                "base": target_base,
                "body": self._build_pr_body(incident, proposal),
                "draft": True,
            }
            pr_resp = await client.post(
                f"{self._api_base}/repos/{repo}/pulls",
                headers=headers,
                json=pr_payload,
            )
            pr_resp.raise_for_status()
            pr_data = pr_resp.json()

            return GitHubPRRecord(
                pr_id=f"pr-{uuid.uuid4().hex[:10]}",
                proposal_id=proposal.proposal_id,
                incident_id=incident.incident_id,
                repo=repo,
                base_branch=target_base,
                branch=fix_branch,
                commit_sha=commit_sha,
                pr_number=int(pr_data["number"]),
                pr_url=str(pr_data["html_url"]),
                pr_status="draft" if pr_data.get("draft", True) else "open",
                commit_status="pushed",
                created_by=actor,
            )

        try:
            if self._injected_client is not None:
                return await _execute(self._injected_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except httpx.HTTPError as exc:
            safe_msg = redact_secrets(str(exc), self._secrets)
            logger.error("GitHub Draft PR API failure for %s: %s", repo, safe_msg)
            raise RuntimeError(f"GitHub API request failed: {safe_msg}") from exc


def build_github_client(
    settings: Settings, client: httpx.AsyncClient | None = None
) -> GitHubPRClient:
    """Construct GitHubPRClient strictly isolated from LLM context."""
    allowed = [r.strip() for r in settings.github_allowed_repos.split(",") if r.strip()]
    app_creds = None
    if settings.github_app_id and settings.github_app_private_key:
        app_creds = GitHubAppCredentials(
            app_id=settings.github_app_id,
            private_key=settings.github_app_private_key,
            installation_id=settings.github_installation_id,
        )
    return GitHubPRClient(
        api_base_url=settings.github_api_base_url,
        token=settings.github_token,
        app_credentials=app_creds,
        allowed_repos=allowed,
        default_base_branch=settings.github_default_base_branch,
        require_approval_before_pr=settings.github_require_approval_before_pr,
        jaeger_ui_base_url=settings.jaeger_ui_base_url,
        dashboard_base_url=settings.dashboard_base_url,
        secrets_to_redact=settings.configured_secrets(),
        client=client,
    )
