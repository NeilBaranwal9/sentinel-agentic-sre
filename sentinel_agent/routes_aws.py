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


_ALLOWED_S3_PREFIXES = ("incidents/", "postmortems/")


def _validate_s3_key(key: str, *, live_mode: bool) -> str:
    clean = key.strip()
    if not clean or ".." in clean or clean.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid S3 object key.")
    if live_mode and not clean.startswith(_ALLOWED_S3_PREFIXES):
        raise HTTPException(
            status_code=403,
            detail="Live S3 inspection is restricted to incidents/ and postmortems/ prefixes.",
        )
    return clean


def _validate_s3_prefix(prefix: str, *, live_mode: bool) -> str:
    clean = prefix.strip()
    if ".." in clean or clean.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid S3 prefix.")
    if live_mode and clean and not clean.startswith(_ALLOWED_S3_PREFIXES):
        raise HTTPException(
            status_code=403,
            detail="Live S3 listing is restricted to incidents/ or postmortems/ prefixes.",
        )
    return clean


def build_aws_router(
    *,
    settings: Settings,
    aws_orchestrator: LocalStackAWSOrchestrator,
) -> APIRouter:
    """Create FastAPI router exposing LocalStack or Live AWS integrations & IAM telemetry."""
    router = APIRouter(prefix="/aws")

    @router.get("/status")
    async def aws_status() -> dict[str, Any]:
        if aws_orchestrator.factory.is_live_aws:
            try:
                return aws_orchestrator.status_snapshot()
            except Exception as exc:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "error": str(exc),
                        "provider": "aws",
                        "emulator": False,
                        "healthy": False,
                        "region": settings.aws_region,
                    },
                ) from exc
        return aws_orchestrator.status_snapshot()

    @router.post("/bootstrap")
    async def aws_bootstrap(request: Request) -> dict[str, Any]:
        if aws_orchestrator.factory.is_live_aws:
            raise HTTPException(
                status_code=403,
                detail="Runtime resource bootstrap is disabled in live AWS mode.",
            )
        require_operator(request, settings)
        try:
            return aws_orchestrator.bootstrap_all()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/pipeline/run")
    async def run_aws_pipeline(payload: PipelineTriggerRequest, request: Request) -> dict[str, Any]:
        if payload.scenario_id not in DEMO_AWS_PAYLOADS:
            if aws_orchestrator.factory.is_live_aws:
                raise HTTPException(status_code=400, detail="Scenario ID is not allowlisted.")
            require_operator(request, settings)
        try:
            result = aws_orchestrator.run_event_pipeline(payload.scenario_id)
            log_structured_audit(
                event_type=(
                    "aws_live_pipeline_run"
                    if aws_orchestrator.factory.is_live_aws
                    else "aws_localstack_pipeline_run"
                ),
                actor="public-demo-visitor" if settings.demo_mode else "sre-operator",
                role="public_demo" if settings.demo_mode else "operator",
                request=request,
                status_code=200,
                cfg=settings,
                incident_id=result["incident_id"],
                detail=f"Ran AWS pipeline ({result.get('provider')}) for {payload.scenario_id}",
            )
            return result
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/s3/objects")
    async def list_s3_objects(prefix: str = Query(default="")) -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        clean_prefix = _validate_s3_prefix(prefix, live_mode=live_mode)
        if not aws_orchestrator.factory.is_enabled:
            if live_mode:
                raise HTTPException(status_code=503, detail="Live AWS integration is disabled.")
            return {"bucket": settings.aws_s3_bucket, "objects": [], "mode": "disabled"}
        try:
            return {
                "bucket": settings.aws_s3_bucket,
                "security": aws_orchestrator.s3.inspect_bucket_security(),
                "objects": aws_orchestrator.s3.list_artifacts(prefix=clean_prefix),
                "mode": "live_aws" if live_mode else "localstack",
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/s3/object")
    async def get_s3_object(key: str = Query(..., min_length=1)) -> dict[str, Any]:
        clean_key = _validate_s3_key(key, live_mode=aws_orchestrator.factory.is_live_aws)
        try:
            return aws_orchestrator.s3.download_artifact(clean_key)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/sqs/status")
    async def get_sqs_status() -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if not aws_orchestrator.factory.is_enabled:
            if live_mode:
                raise HTTPException(status_code=503, detail="Live AWS integration is disabled.")
            return {"mode": "disabled", "queues": {}}
        try:
            return {
                "mode": "live_aws" if live_mode else "localstack",
                "queues": aws_orchestrator.sqs.get_queue_metrics(),
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/sqs/simulate-dlq")
    async def simulate_sqs_dlq(request: Request) -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if not settings.demo_mode:
            require_operator(request, settings)
        try:
            if not live_mode:
                aws_orchestrator.sqs.ensure_queues()
            res = aws_orchestrator.sqs.simulate_retry_to_dlq(
                payload={
                    "incident_id": "inc-dlq-poison-pill",
                    "service": "order-service",
                    "reason": "Simulated poison-pill event verifying SQS MaxReceiveCount -> DLQ.",
                },
                max_attempts=2,
            )
            return {"mode": "live_aws" if live_mode else "localstack", **res}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/sns/status")
    async def get_sns_status() -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if not aws_orchestrator.factory.is_enabled:
            if live_mode:
                raise HTTPException(status_code=503, detail="Live AWS integration is disabled.")
            return {"mode": "disabled", "subscriptions": [], "recent_deliveries": []}
        try:
            return {
                "mode": "live_aws" if live_mode else "localstack",
                **aws_orchestrator.get_sns_status_with_deliveries(),
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/lambda/status")
    async def get_lambda_status() -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if not aws_orchestrator.factory.is_enabled:
            return {"mode": "disabled", "functions": []}
        try:
            proc = aws_orchestrator.lambda_mgr.get_function_status(
                settings.aws_lambda_function_name
            )
            funcs = [proc]
            if live_mode and settings.aws_lambda_api_function_name:
                funcs.append(
                    aws_orchestrator.lambda_mgr.get_function_status(
                        settings.aws_lambda_api_function_name
                    )
                )
            return {"mode": "live_aws" if live_mode else "localstack", "functions": funcs}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/lambda/invoke")
    async def invoke_lambda(payload: LambdaInvokeRequest, request: Request) -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if payload.scenario_id not in DEMO_AWS_PAYLOADS:
            if live_mode:
                raise HTTPException(status_code=400, detail="Scenario ID is not allowlisted.")
            require_operator(request, settings)
        event = dict(DEMO_AWS_PAYLOADS.get(payload.scenario_id, DEMO_AWS_PAYLOADS["demo-db-pool"]))
        if payload.force_error:
            event["force_error"] = True
        try:
            if not live_mode:
                aws_orchestrator.lambda_mgr.deploy_function()
            return aws_orchestrator.lambda_mgr.invoke_normalizer(event)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/dynamodb/incidents")
    async def list_dynamodb_incidents(service: str = Query(default="")) -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if not aws_orchestrator.factory.is_enabled:
            if live_mode:
                raise HTTPException(status_code=503, detail="Live AWS integration is disabled.")
            return {"table": settings.aws_dynamodb_table_name, "items": [], "mode": "disabled"}
        try:
            items = (
                aws_orchestrator.dynamodb.query_by_service(service)
                if service.strip()
                else aws_orchestrator.dynamodb.list_all(limit=25)
            )
            return {
                "table": settings.aws_dynamodb_table_name,
                "items": items,
                "mode": "live_aws" if live_mode else "localstack",
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/iam/policies")
    async def inspect_iam_policies() -> dict[str, Any]:
        live_mode = aws_orchestrator.factory.is_live_aws
        if live_mode:
            try:
                ident = aws_orchestrator.factory.get_caller_identity()
                sqs_info = aws_orchestrator.sqs.get_queue_metrics()
                return {
                    "mode": "live_aws",
                    **aws_orchestrator.iam.audit_live_roles(
                        sqs_queue_arn=sqs_info["main"]["queue_arn"],
                        account_id=ident["account_id"],
                    ),
                }
            except Exception as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc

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
        live_mode = aws_orchestrator.factory.is_live_aws
        if not aws_orchestrator.factory.is_enabled:
            if live_mode:
                raise HTTPException(status_code=503, detail="Live AWS integration is disabled.")
            return {"mode": "disabled", "log_events": [], "alarms": [], "metrics": []}
        try:
            return {
                "mode": "live_aws" if live_mode else "localstack",
                **aws_orchestrator.cloudwatch.get_telemetry_snapshot(),
            }
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return router


def _static_iam_snapshot(settings: Settings) -> dict[str, Any]:
    specs = build_least_privilege_role_specs(
        s3_bucket=settings.aws_s3_bucket,
        sqs_queue_arn=f"arn:aws:sqs:{settings.aws_region}:000000000000:{settings.aws_sqs_queue_name}",
        dynamodb_table_name=settings.aws_dynamodb_table_name,
        region=settings.aws_region,
        role_prefix=settings.aws_iam_role_prefix,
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
