from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from sentinel_agent.agent import SentinelAgent
from sentinel_agent.aws import LocalStackAWSOrchestrator
from sentinel_agent.config import Settings
from sentinel_agent.dedup import AlertDeduplicator
from sentinel_agent.demo import seed_demo_incidents
from sentinel_agent.integrations import NotificationService, build_github_client
from sentinel_agent.llm_provider import LLMProvider
from sentinel_agent.mcp_client import MCPManagerFactory
from sentinel_agent.postmortems import PostmortemGenerator
from sentinel_agent.remediation import RemediationEngine
from sentinel_agent.routes_auth_demo import build_auth_demo_router
from sentinel_agent.routes_aws import build_aws_router
from sentinel_agent.routes_execution import build_execution_router
from sentinel_agent.routes_incidents import _classify_custom_logs, build_incidents_router
from sentinel_agent.routes_integrations import build_integrations_router
from sentinel_agent.routes_postmortems import build_postmortems_router
from sentinel_agent.schemas import IncidentRecord
from sentinel_agent.security import (
    ApiPrefixMiddleware,
    RequestSizeLimitMiddleware,
    SecurityAndRateLimitMiddleware,
)
from sentinel_agent.store import EventBroker, IncidentStore

__all__ = ["_classify_custom_logs", "create_app"]


def _configure_logging() -> None:
    sentinel_logger = logging.getLogger("sentinel")
    sentinel_logger.setLevel(logging.INFO)
    if not sentinel_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
        sentinel_logger.addHandler(handler)


def _make_investigation_scheduler(
    *,
    agent: SentinelAgent,
    aws_orchestrator: Any,
    notifications: NotificationService,
    active_tasks: set[asyncio.Task[IncidentRecord]],
) -> Any:
    def _schedule_investigation(incident_id: str) -> None:
        async def _run_and_notify() -> IncidentRecord:
            rec = await agent.investigate(incident_id)
            if rec.report is not None:
                aws_orchestrator.sync_incident_best_effort(
                    incident_id=rec.incident_id,
                    service=rec.service,
                    alert_name=rec.alert_name,
                    status=rec.status,
                    severity=rec.report.severity,
                    root_cause_category=rec.report.root_cause_category,
                    confidence=rec.report.confidence,
                    mttr_seconds=max(0.0, rec.duration_ms / 1000.0),
                )
            if notifications.slack_configured:
                await notifications.notify_slack(rec, "investigation_completed")
            if (
                notifications.pagerduty_configured
                and rec.report is not None
                and not rec.report.is_false_positive
            ):
                await notifications.notify_pagerduty(rec, "trigger")
            return rec

        task: asyncio.Task[IncidentRecord] = asyncio.create_task(_run_and_notify())
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)

    return _schedule_investigation


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    mcp_factory: MCPManagerFactory | None = None,
    executor_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create configured Sentinel Agent FastAPI application."""
    _configure_logging()
    cfg = settings or Settings()
    store = IncidentStore(cfg.effective_database_url)
    broker = EventBroker()
    dedup = AlertDeduplicator(cooldown_seconds=cfg.dedup_cooldown_seconds)
    remediation_engine = RemediationEngine(
        repo_root=cfg.effective_repo_root,
        test_timeout_seconds=cfg.remediation_test_timeout_seconds,
    )
    postmortem_generator = PostmortemGenerator(export_dir=Path(cfg.postmortem_export_dir))
    github_client = build_github_client(cfg)
    notifications = NotificationService(settings=cfg, store=store)
    aws_orchestrator = LocalStackAWSOrchestrator(cfg)
    agent = SentinelAgent(
        settings=cfg,
        store=store,
        broker=broker,
        provider=provider,
        mcp_factory=mcp_factory,
    )
    active_tasks: set[asyncio.Task[IncidentRecord]] = set()
    demo_tasks: set[asyncio.Task[Any]] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if cfg.demo_mode:
            seed_demo_incidents(store)
        yield
        for task in [*active_tasks, *demo_tasks]:
            if not task.done():
                task.cancel()
        for task in [*active_tasks, *demo_tasks]:
            with suppress(BaseException):
                await task
        store.dispose()

    app = FastAPI(
        title="Sentinel Incident Response Agent",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if cfg.environment == "prod" else "/docs",
        redoc_url=None if cfg.environment == "prod" else "/redoc",
        openapi_url=None if cfg.environment == "prod" else "/openapi.json",
    )
    app.add_middleware(
        SecurityAndRateLimitMiddleware,
        general_limit_per_min=cfg.rate_limit_requests_per_minute,
        demo_trigger_limit_per_min=cfg.demo_trigger_rate_limit_per_minute,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.parsed_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Sentinel-Signature",
            "X-Webhook-Secret",
        ],
    )
    app.add_middleware(ApiPrefixMiddleware, prefix="/api/sentinel")
    app.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=cfg.max_request_body_bytes)
    app.state.settings = cfg
    app.state.store = store
    app.state.broker = broker
    app.state.dedup = dedup
    app.state.agent = agent
    app.state.aws_orchestrator = aws_orchestrator
    app.state.tasks = active_tasks

    schedule_investigation = _make_investigation_scheduler(
        agent=agent,
        aws_orchestrator=aws_orchestrator,
        notifications=notifications,
        active_tasks=active_tasks,
    )
    app.include_router(
        build_auth_demo_router(
            settings=cfg,
            store=store,
            broker=broker,
            postmortem_generator=postmortem_generator,
            demo_tasks=demo_tasks,
        )
    )
    app.include_router(
        build_incidents_router(
            settings=cfg,
            store=store,
            broker=broker,
            dedup=dedup,
            remediation_engine=remediation_engine,
            notifications=notifications,
            schedule_investigation=schedule_investigation,
        )
    )
    app.include_router(
        build_integrations_router(
            settings=cfg,
            store=store,
            broker=broker,
            github_client=github_client,
            notifications=notifications,
        )
    )
    app.include_router(
        build_execution_router(
            settings=cfg,
            store=store,
            broker=broker,
            notifications=notifications,
            executor_client=executor_client,
        )
    )
    app.include_router(
        build_postmortems_router(
            settings=cfg,
            store=store,
            generator=postmortem_generator,
        )
    )
    app.include_router(build_aws_router(settings=cfg, aws_orchestrator=aws_orchestrator))
    return app


_CACHED_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily instantiate the default FastAPI app when ASGI servers load `main:app`."""
    global _CACHED_APP
    if name == "app":
        if _CACHED_APP is None:
            _CACHED_APP = create_app()
        return _CACHED_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
