from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sentinel_agent.schemas import (
    ExecutionActionType,
    ExecutionApprovalToken,
    ExecutionRecord,
    utc_now,
)

ALLOWED_EXECUTION_ACTIONS: frozenset[str] = frozenset(
    {
        "k8s_pod_restart",
        "k8s_deployment_rollback",
        "k8s_scale_replicas",
        "k8s_apply_patch",
        "revert_app_change",
        "trigger_github_workflow",
    }
)
ALLOWED_K8S_NAMESPACES: frozenset[str] = frozenset({"sentinel", "default", "staging"})
_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
_SAFE_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class PolicyViolationError(PermissionError):
    """Raised when an execution request violates HITL, RBAC, allowlist, or token policy."""


def compute_action_hash(
    *,
    incident_id: str,
    action_type: ExecutionActionType | str,
    target_service: str,
    parameters: dict[str, Any],
    proposal_hash: str = "",
) -> str:
    """Compute canonical SHA-256 digest binding action, target, params, and proposal."""
    canonical = {
        "incident_id": incident_id,
        "action_type": str(action_type),
        "target_service": target_service,
        "parameters": parameters,
        "proposal_hash": proposal_hash,
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _token_signing_payload(
    *,
    approval_id: str,
    execution_id: str,
    incident_id: str,
    action_type: str,
    action_hash: str,
    actor: str,
    reason: str,
    nonce: str,
    issued_at: datetime,
    expires_at: datetime,
) -> bytes:
    msg = {
        "approval_id": approval_id,
        "execution_id": execution_id,
        "incident_id": incident_id,
        "action_type": action_type,
        "action_hash": action_hash,
        "actor": actor,
        "reason": reason,
        "nonce": nonce,
        "issued_at": issued_at.astimezone(UTC).isoformat(),
        "expires_at": expires_at.astimezone(UTC).isoformat(),
    }
    return json.dumps(msg, sort_keys=True, separators=(",", ":")).encode("utf-8")


def issue_approval_token(
    *,
    execution: ExecutionRecord,
    actor: str,
    reason: str,
    ttl_seconds: int,
    shared_secret: str,
) -> ExecutionApprovalToken:
    """Mint HMAC-SHA256 signed single-use approval bound to exact action_hash and expiry."""
    if not shared_secret.strip():
        raise ValueError("Executor shared secret must be configured before issuing approvals.")
    if not actor.strip():
        raise ValueError("Approval actor identity is required.")
    if len(reason.strip()) < 3:
        raise ValueError("Approval reason (>=3 characters) is required.")

    approval_id = f"apr-{uuid.uuid4().hex[:10]}"
    nonce = uuid.uuid4().hex
    issued = utc_now()
    expires = issued + timedelta(seconds=ttl_seconds)
    payload = _token_signing_payload(
        approval_id=approval_id,
        execution_id=execution.execution_id,
        incident_id=execution.incident_id,
        action_type=execution.action_type,
        action_hash=execution.action_hash,
        actor=actor.strip(),
        reason=reason.strip(),
        nonce=nonce,
        issued_at=issued,
        expires_at=expires,
    )
    signature = hmac.new(shared_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return ExecutionApprovalToken(
        approval_id=approval_id,
        execution_id=execution.execution_id,
        incident_id=execution.incident_id,
        action_type=execution.action_type,
        action_hash=execution.action_hash,
        actor=actor.strip(),
        reason=reason.strip(),
        nonce=nonce,
        issued_at=issued,
        expires_at=expires,
        signature=signature,
    )


def verify_approval_token(
    *,
    execution: ExecutionRecord,
    token: ExecutionApprovalToken | None,
    shared_secret: str,
    now: datetime | None = None,
) -> None:
    """Validate signature, identity/reason, expiry, and strict action-hash binding."""
    if token is None:
        raise PolicyViolationError(
            "Explicit human approval token is required before executing production actions."
        )
    if not token.actor.strip() or len(token.reason.strip()) < 3:
        raise PolicyViolationError("Approval token missing valid actor identity or reason.")
    if token.execution_id != execution.execution_id or token.incident_id != execution.incident_id:
        raise PolicyViolationError("Approval token does not match target execution/incident ID.")
    if token.action_type != execution.action_type:
        raise PolicyViolationError("Approval token action_type mismatch.")

    recomputed_hash = compute_action_hash(
        incident_id=execution.incident_id,
        action_type=execution.action_type,
        target_service=execution.target_service,
        parameters=execution.parameters,
        proposal_hash=execution.proposal_hash,
    )
    if recomputed_hash != execution.action_hash or token.action_hash != recomputed_hash:
        raise PolicyViolationError(
            "Proposal or action parameters were modified after approval (hash mismatch)."
        )

    payload = _token_signing_payload(
        approval_id=token.approval_id,
        execution_id=token.execution_id,
        incident_id=token.incident_id,
        action_type=token.action_type,
        action_hash=token.action_hash,
        actor=token.actor,
        reason=token.reason,
        nonce=token.nonce,
        issued_at=token.issued_at,
        expires_at=token.expires_at,
    )
    expected_sig = hmac.new(shared_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, token.signature):
        raise PolicyViolationError("Invalid approval token cryptographic signature.")

    current = now or utc_now()
    if current >= token.expires_at:
        raise PolicyViolationError(
            f"Approval token '{token.approval_id}' expired at {token.expires_at.isoformat()}."
        )


def verify_execution_policy(
    execution: ExecutionRecord,
    *,
    allowed_repos: list[str] | None = None,
    allowed_workflows: list[str] | None = None,
) -> None:
    """Enforce strict allowlists and bounded parameters (zero arbitrary shell commands)."""
    if execution.action_type not in ALLOWED_EXECUTION_ACTIONS:
        raise PolicyViolationError(
            f"Action '{execution.action_type}' is not in the permitted execution allowlist."
        )
    if not _SAFE_NAME_RE.match(execution.target_service):
        raise PolicyViolationError(f"Unsafe target_service name: {execution.target_service!r}")

    params = execution.parameters
    for forbidden_key in ("command", "shell", "cmd", "bash", "script", "raw_kubectl"):
        if forbidden_key in params:
            raise PolicyViolationError(
                f"Arbitrary shell/CLI parameter '{forbidden_key}' is strictly forbidden."
            )

    if execution.action_type.startswith("k8s_"):
        ns = str(params.get("namespace", "sentinel"))
        if ns not in ALLOWED_K8S_NAMESPACES:
            raise PolicyViolationError(f"Namespace '{ns}' not permitted by least-privilege RBAC.")
        if execution.action_type == "k8s_scale_replicas":
            try:
                replicas = int(params.get("replicas", 0))
            except (TypeError, ValueError) as exc:
                raise PolicyViolationError("replicas must be an integer.") from exc
            if replicas < 1 or replicas > 20:
                raise PolicyViolationError("replicas must be bounded strictly within [1, 20].")
        elif execution.action_type == "k8s_apply_patch":
            manifest = str(params.get("manifest_path", ""))
            if (
                not manifest.startswith("deploy/k8s/")
                or ".." in manifest
                or not manifest.endswith((".yaml", ".yml"))
            ):
                raise PolicyViolationError(
                    f"Kubernetes patch manifest_path must reside under deploy/k8s/: {manifest!r}"
                )

    elif execution.action_type == "trigger_github_workflow":
        repo = str(params.get("repo", ""))
        workflow_id = str(params.get("workflow_id", ""))
        if not _SAFE_REPO_RE.match(repo):
            raise PolicyViolationError(f"Invalid GitHub repository for workflow dispatch: {repo!r}")
        if allowed_repos and repo not in allowed_repos:
            raise PolicyViolationError(f"Repository '{repo}' not in executor allowlist.")
        if not workflow_id or not _SAFE_NAME_RE.match(workflow_id):
            raise PolicyViolationError(f"Invalid workflow_id: {workflow_id!r}")
        if allowed_workflows and workflow_id not in allowed_workflows:
            raise PolicyViolationError(f"Workflow '{workflow_id}' not in allowlist.")
