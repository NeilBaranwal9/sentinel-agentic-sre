from __future__ import annotations

import asyncio
import hmac
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from sentinel_agent.config import Settings
from sentinel_agent.demo import list_demo_scenarios, simulate_demo_investigation
from sentinel_agent.postmortems import PostmortemGenerator
from sentinel_agent.schemas import (
    AuthLoginRequest,
    AuthSessionStatus,
    DemoScenarioSpec,
    PostmortemRecord,
)
from sentinel_agent.security import (
    OPERATOR_COOKIE_NAME,
    log_structured_audit,
    resolve_operator_identity,
    sign_operator_session_cookie,
)
from sentinel_agent.store import EventBroker, IncidentStore


def _build_session_status(
    *,
    authenticated: bool,
    actor: str,
    cfg: Settings,
    operator_login_enabled: bool | None = None,
) -> AuthSessionStatus:
    return AuthSessionStatus(
        authenticated=authenticated,
        role="operator" if authenticated else "public_demo",
        actor=actor,
        demo_mode=cfg.demo_mode,
        auth_enforced=cfg.is_auth_enforced,
        operator_login_enabled=(
            bool(cfg.operator_auth_token.strip())
            if operator_login_enabled is None
            else operator_login_enabled
        ),
        environment=cfg.environment,
    )


def _require_demo_enabled(cfg: Settings) -> None:
    if not cfg.demo_mode and cfg.environment == "prod":
        raise HTTPException(status_code=403, detail="DEMO_MODE is disabled.")


def build_auth_demo_router(
    *,
    settings: Settings,
    store: IncidentStore,
    broker: EventBroker,
    postmortem_generator: PostmortemGenerator,
    demo_tasks: set[asyncio.Task[Any]],
) -> APIRouter:
    """Create FastAPI router for health probes, operator auth, and simulated demos."""
    cfg = settings
    router = APIRouter()

    @router.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "sentinel-agent",
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "demo_mode": cfg.demo_mode,
        }

    @router.get("/ready")
    async def ready() -> JSONResponse:
        if store.ping():
            return JSONResponse(status_code=200, content={"status": "ready", "database": "ok"})
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "error"})

    @router.get("/auth/session", response_model=AuthSessionStatus)
    async def get_auth_session(request: Request) -> AuthSessionStatus:
        is_auth, actor = resolve_operator_identity(request, cfg)
        return _build_session_status(authenticated=is_auth, actor=actor, cfg=cfg)

    @router.post("/auth/login", response_model=AuthSessionStatus)
    async def login_operator(
        payload: AuthLoginRequest,
        request: Request,
        response: Response,
    ) -> AuthSessionStatus:
        expected = cfg.operator_auth_token.strip()
        if not expected:
            raise HTTPException(
                status_code=403,
                detail="Operator login disabled because OPERATOR_AUTH_TOKEN is not configured.",
            )
        if not hmac.compare_digest(payload.token.strip(), expected):
            log_structured_audit(
                event_type="operator_login_failed",
                actor=payload.actor,
                role="public_demo",
                request=request,
                status_code=401,
                cfg=cfg,
                detail="Invalid operator token submitted.",
            )
            raise HTTPException(status_code=401, detail="Invalid operator credentials.")

        cookie_val = sign_operator_session_cookie(actor=payload.actor, cfg=cfg)
        is_https = (
            cfg.cookie_secure
            or request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        )
        response.set_cookie(
            key=OPERATOR_COOKIE_NAME,
            value=cookie_val,
            max_age=cfg.session_ttl_seconds,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        log_structured_audit(
            event_type="operator_login_succeeded",
            actor=payload.actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            detail="Issued signed HttpOnly operator session cookie.",
        )
        return _build_session_status(
            authenticated=True,
            actor=payload.actor,
            cfg=cfg,
            operator_login_enabled=True,
        )

    @router.post("/auth/logout")
    async def logout_operator(request: Request, response: Response) -> dict[str, str]:
        _, actor = resolve_operator_identity(request, cfg)
        response.delete_cookie(key=OPERATOR_COOKIE_NAME, path="/")
        log_structured_audit(
            event_type="operator_logout",
            actor=actor,
            role="public_demo",
            request=request,
            status_code=200,
            cfg=cfg,
            detail="Cleared operator session cookie.",
        )
        return {"status": "logged_out"}

    @router.get("/demo/scenarios", response_model=list[DemoScenarioSpec])
    async def get_demo_scenarios() -> list[DemoScenarioSpec]:
        return list_demo_scenarios()

    @router.post("/demo/incidents/{scenario_id}/trigger")
    async def trigger_demo_incident(scenario_id: str, request: Request) -> Any:
        _require_demo_enabled(cfg)
        try:
            rec = await simulate_demo_investigation(
                scenario_id=scenario_id,
                store=store,
                broker=broker,
                step_delay_seconds=0.25 if cfg.demo_mode else 0.05,
                background_tasks=demo_tasks,
                max_demo_incidents=cfg.max_demo_incidents,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        log_structured_audit(
            event_type="demo_incident_triggered",
            actor="public-demo-visitor",
            role="public_demo",
            request=request,
            status_code=202,
            cfg=cfg,
            incident_id=rec.incident_id,
            detail=f"Triggered predefined demo scenario '{scenario_id}'.",
        )
        return JSONResponse(
            status_code=202,
            content={
                "status": "accepted",
                "incident_id": rec.incident_id,
                "scenario_id": scenario_id,
                "is_simulated": True,
            },
        )

    @router.post("/demo/incidents/{incident_id}/postmortem", response_model=PostmortemRecord)
    async def generate_demo_postmortem(incident_id: str, request: Request) -> PostmortemRecord:
        _require_demo_enabled(cfg)
        incident = store.get_incident(incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        if not incident.is_simulated:
            raise HTTPException(
                status_code=403,
                detail="Public demo postmortem endpoint only supports simulated demo incidents.",
            )
        pm = postmortem_generator.generate(
            incident=incident,
            audit_events=store.list_audit_events(incident_id),
            remediations=store.list_remediations(incident_id=incident_id),
            prs=store.list_github_prs(incident_id=incident_id),
            executions=[],
        )
        store.save_postmortem(pm)
        log_structured_audit(
            event_type="demo_postmortem_generated",
            actor="public-demo-visitor",
            role="public_demo",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"Generated simulated demo postmortem {pm.postmortem_id}.",
        )
        return pm

    return router
