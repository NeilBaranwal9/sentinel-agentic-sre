from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from sentinel_agent.aws.iam_audit import (
    build_least_privilege_role_specs,
    validate_iam_policy_least_privilege,
)
from sentinel_agent.aws.orchestrator import DEMO_AWS_PAYLOADS, LocalStackAWSOrchestrator
from sentinel_agent.config import Settings
from sentinel_agent.security import log_structured_audit, require_operator


class PipelineTriggerRequest(BaseModel):
    scenario_id: str = Field(default="demo-db-pool")


class LambdaInvokeRequest(BaseModel):
    scenario_id: str = Field(default="demo-db-pool")
    force_error: bool = Field(default=False)


def build_aws_router(
    *,
    settings: Settings,
    aws_orchestrator: LocalStackAWSOrchestrator,
) -> APIRouter:
    """Create FastAPI router exposing zero-cost LocalStack AWS integrations & IAM telemetry."""
    router = APIRouter(prefix="/aws")

    @router.get("/status")
    async def aws_status() -> dict[str, Any]:
        return aws_orchestrator.status_snapshot()

    @router.post("/bootstrap")
    async def aws_bootstrap(request: Request) -> dict[str, Any]:
        require_operator(request, settings)
        try:
            return aws_orchestrator.bootstrap_all()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/pipeline/run")
    async def run_aws_pipeline(payload: PipelineTriggerRequest, request: Request) -> dict[str, Any]:
        if payload.scenario_id not in DEMO_AWS_PAYLOADS:
            require_operator(request, settings)
        try:
            result = aws_orchestrator.run_event_pipeline(payload.scenario_id)
            log_structured_audit(
                event_type="aws_localstack_pipeline_run",
                actor="public-demo-visitor" if settings.demo_mode else "sre-operator",
                role="public_demo" if settings.demo_mode else "operator",
                request=request,
                status_code=200,
                cfg=settings,
                incident_id=result["incident_id"],
                detail=f"Ran zero-cost LocalStack pipeline for {payload.scenario_id}",
            )
            return result
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/s3/objects")
    async def list_s3_objects(prefix: str = Query(default="")) -> dict[str, Any]:
        if not aws_orchestrator.factory.is_enabled:
            return {"bucket": settings.aws_s3_bucket, "objects": [], "mode": "disabled"}
        try:
            return {
                "bucket": settings.aws_s3_bucket,
                "security": aws_orchestrator.s3.inspect_bucket_security(),
                "objects": aws_orchestrator.s3.list_artifacts(prefix=prefix),
                "mode": "localstack",
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/s3/object")
    async def get_s3_object(key: str = Query(..., min_length=1)) -> dict[str, Any]:
        if ".." in key or key.startswith("/"):
            raise HTTPException(status_code=400, detail="Invalid S3 object key.")
        try:
            return aws_orchestrator.s3.download_artifact(key)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/sqs/status")
    async def get_sqs_status() -> dict[str, Any]:
        if not aws_orchestrator.factory.is_enabled:
            return {"mode": "disabled", "queues": {}}
        try:
            return {"mode": "localstack", "queues": aws_orchestrator.sqs.get_queue_metrics()}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/sqs/simulate-dlq")
    async def simulate_sqs_dlq(request: Request) -> dict[str, Any]:
        if not settings.demo_mode:
            require_operator(request, settings)
        try:
            aws_orchestrator.sqs.ensure_queues()
            res = aws_orchestrator.sqs.simulate_retry_to_dlq(
                payload={
                    "incident_id": "inc-dlq-poison-pill",
                    "service": "order-service",
                    "reason": "Simulated poison-pill event verifying SQS MaxReceiveCount -> DLQ.",
                },
                max_attempts=2,
            )
            return {"mode": "localstack", **res}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/sns/status")
    async def get_sns_status() -> dict[str, Any]:
        if not aws_orchestrator.factory.is_enabled:
            return {"mode": "disabled", "subscriptions": [], "recent_deliveries": []}
        try:
            return {"mode": "localstack", **aws_orchestrator.sns.get_status()}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/lambda/invoke")
    async def invoke_lambda(payload: LambdaInvokeRequest, request: Request) -> dict[str, Any]:
        if payload.scenario_id not in DEMO_AWS_PAYLOADS:
            require_operator(request, settings)
        event = dict(DEMO_AWS_PAYLOADS.get(payload.scenario_id, DEMO_AWS_PAYLOADS["demo-db-pool"]))
        if payload.force_error:
            event["force_error"] = True
        try:
            aws_orchestrator.lambda_mgr.deploy_function()
            return aws_orchestrator.lambda_mgr.invoke_normalizer(event)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/dynamodb/incidents")
    async def list_dynamodb_incidents(service: str = Query(default="")) -> dict[str, Any]:
        if not aws_orchestrator.factory.is_enabled:
            return {"table": settings.aws_dynamodb_table_name, "items": [], "mode": "disabled"}
        try:
            items = (
                aws_orchestrator.dynamodb.query_by_service(service)
                if service.strip()
                else aws_orchestrator.dynamodb.list_all()
            )
            return {
                "table": settings.aws_dynamodb_table_name,
                "items": items,
                "mode": "localstack",
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/iam/policies")
    async def inspect_iam_policies() -> dict[str, Any]:
        if aws_orchestrator.factory.is_enabled:
            try:
                sqs_info = aws_orchestrator.sqs.ensure_queues()
                return {
                    "mode": "localstack",
                    **aws_orchestrator.iam.ensure_and_audit_roles(
                        sqs_queue_arn=sqs_info["queue_arn"]
                    ),
                }
            except Exception as exc:
                return {
                    "mode": "static_fallback",
                    "localstack_error": str(exc),
                    **_static_iam_snapshot(settings),
                }
        return {"mode": "static_only", **_static_iam_snapshot(settings)}

    @router.get("/cloudwatch/telemetry")
    async def inspect_cloudwatch_telemetry() -> dict[str, Any]:
        if not aws_orchestrator.factory.is_enabled:
            return {"mode": "disabled", "log_events": [], "alarms": [], "metrics": []}
        try:
            return {"mode": "localstack", **aws_orchestrator.cloudwatch.get_telemetry_snapshot()}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return router


def _static_iam_snapshot(settings: Settings) -> dict[str, Any]:
    specs = build_least_privilege_role_specs(
        s3_bucket=settings.aws_s3_bucket,
        sqs_queue_arn=f"arn:aws:sqs:{settings.aws_region}:000000000000:{settings.aws_sqs_queue_name}",
        dynamodb_table_name=settings.aws_dynamodb_table_name,
        region=settings.aws_region,
    )
    roles = []
    all_valid = True
    for s in specs:
        check = validate_iam_policy_least_privilege(s["policy_document"])
        if not check["valid"]:
            all_valid = False
        roles.append(
            {
                "role_name": s["role_name"],
                "role_arn": f"arn:aws:iam::000000000000:role/{s['role_name']}",
                "duty": s["duty"],
                "description": s["description"],
                "static_validation": check,
                "policy_document": s["policy_document"],
                "simulation_checks": [],
            }
        )
    return {
        "all_static_checks_passed": all_valid,
        "iam_enforcement_note": (
            "Offline least-privilege IAM policy definition validated statically."
        ),
        "roles": roles,
    }
