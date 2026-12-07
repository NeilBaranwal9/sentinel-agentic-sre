from __future__ import annotations

import asyncio
import hmac
import logging
import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from remediation_executor.k8s_simulator import KubernetesAdapter, SimulatedKubernetesCluster
from remediation_executor.policy import (
    PolicyViolationError,
    verify_approval_token,
    verify_execution_policy,
)
from sentinel_agent.sanitizer import redact_secrets
from sentinel_agent.schemas import ExecutionRecord, utc_now

logger = logging.getLogger("sentinel.executor")


class ExecuteCommandRequest(BaseModel):
    """Signed execution request submitted by Sentinel Agent after HITL approval."""

    execution: ExecutionRecord
    dry_run: bool = True
    timeout_seconds: float = 30.0


class ExecuteCommandResponse(BaseModel):
    """Result of policy enforcement, execution, and post-action verification."""

    execution_id: str
    status: str
    dry_run: bool
    output: str
    verification_passed: bool
    verification_detail: str
    halted_further_actions: bool = False


def create_executor_app(
    *,
    shared_secret: str | None = None,
    allowed_repos: list[str] | None = None,
    allowed_workflows: list[str] | None = None,
    default_dry_run: bool | None = None,
    adapter: KubernetesAdapter | None = None,
) -> FastAPI:
    """Create restricted, approval-gated Remediation Executor FastAPI service."""
    secret = (
        shared_secret
        or os.getenv("EXECUTOR_SHARED_SECRET")
        or "sentinel-dev-executor-secret-change-in-prod"
    )
    repos = (
        allowed_repos
        if allowed_repos is not None
        else [r.strip() for r in os.getenv("GITHUB_ALLOWED_REPOS", "").split(",") if r.strip()]
    )
    workflows = (
        allowed_workflows
        if allowed_workflows is not None
        else [
            w.strip()
            for w in os.getenv("EXECUTOR_ALLOWED_WORKFLOWS", "ci.yml,deploy-aws.yml").split(",")
            if w.strip()
        ]
    )
    env_dry = os.getenv("EXECUTOR_DRY_RUN", "true").lower() in ("1", "true", "yes")
    force_dry_run = default_dry_run if default_dry_run is not None else env_dry
    k8s = adapter or KubernetesAdapter(
        api_url=os.getenv("KUBERNETES_API_URL", ""),
        bearer_token=os.getenv("KUBERNETES_BEARER_TOKEN", ""),
        simulator=SimulatedKubernetesCluster(),
    )
    used_nonces: set[str] = set()
    idempotent_results: dict[str, ExecuteCommandResponse] = {}
    audit_trail: list[dict[str, Any]] = []

    app = FastAPI(title="Sentinel Restricted Remediation Executor", version="2.0.0")
    app.state.k8s = k8s
    app.state.used_nonces = used_nonces
    app.state.audit_trail = audit_trail

    def _audit(execution_id: str, actor: str, stage: str, detail: str) -> None:
        audit_trail.append(
            {
                "execution_id": execution_id,
                "actor": actor,
                "stage": stage,
                "detail": redact_secrets(detail, [secret]),
                "timestamp": utc_now().isoformat(),
            }
        )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "remediation-executor",
            "dry_run_default": force_dry_run,
            "live_kubernetes": k8s.is_live_cluster,
        }

    @app.get("/k8s/state")
    async def get_k8s_state() -> dict[str, Any]:
        return k8s.simulator.snapshot()

    @app.get("/audit")
    async def get_audit_trail() -> list[dict[str, Any]]:
        return list(audit_trail)

    @app.post("/execute", response_model=ExecuteCommandResponse)
    async def execute_action(
        req: ExecuteCommandRequest,
        x_executor_secret: str = Header(default=""),
    ) -> ExecuteCommandResponse:
        if not x_executor_secret or not hmac.compare_digest(x_executor_secret, secret):
            raise HTTPException(
                status_code=403,
                detail="Unauthorized: missing or invalid executor write credential.",
            )

        execution = req.execution
        if execution.idempotency_key in idempotent_results:
            return idempotent_results[execution.idempotency_key]

        actor = execution.approval.actor if execution.approval else "unknown"
        try:
            verify_execution_policy(
                execution,
                allowed_repos=repos,
                allowed_workflows=workflows,
            )
            verify_approval_token(
                execution=execution,
                token=execution.approval,
                shared_secret=secret,
            )
            assert execution.approval is not None
            if execution.approval.nonce in used_nonces:
                raise PolicyViolationError(
                    f"Approval replay rejected: nonce '{execution.approval.nonce}' "
                    "already consumed."
                )
            used_nonces.add(execution.approval.nonce)
        except PolicyViolationError as exc:
            _audit(execution.execution_id, actor, "policy_rejected", str(exc))
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        effective_dry_run = force_dry_run or req.dry_run
        _audit(
            execution.execution_id,
            actor,
            "policy_verified",
            f"Approved {execution.action_type} on {execution.target_service} "
            f"(dry_run={effective_dry_run}).",
        )

        try:
            output = await asyncio.wait_for(
                k8s.execute_action(
                    action_type=execution.action_type,
                    target_service=execution.target_service,
                    parameters=execution.parameters,
                    dry_run=effective_dry_run,
                ),
                timeout=max(0.05, req.timeout_seconds),
            )
        except TimeoutError:
            msg = f"Execution timed out after {req.timeout_seconds}s; halting further actions."
            _audit(execution.execution_id, actor, "execution_timeout", msg)
            res = ExecuteCommandResponse(
                execution_id=execution.execution_id,
                status="failed",
                dry_run=effective_dry_run,
                output=msg,
                verification_passed=False,
                verification_detail=msg,
                halted_further_actions=True,
            )
            idempotent_results[execution.idempotency_key] = res
            return res

        ver_ok, ver_detail = await k8s.verify_health(
            action_type=execution.action_type,
            target_service=execution.target_service,
            parameters=execution.parameters,
        )
        final_status = "verified" if ver_ok else "verification_failed"
        _audit(
            execution.execution_id,
            actor,
            final_status,
            f"output={output} | verification={ver_detail}",
        )
        res = ExecuteCommandResponse(
            execution_id=execution.execution_id,
            status=final_status,
            dry_run=effective_dry_run,
            output=output,
            verification_passed=ver_ok,
            verification_detail=ver_detail,
            halted_further_actions=not ver_ok,
        )
        idempotent_results[execution.idempotency_key] = res
        return res

    return app


app = create_executor_app()
