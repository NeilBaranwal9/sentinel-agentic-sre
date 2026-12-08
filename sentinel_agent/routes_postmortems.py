from __future__ import annotations

import json
from collections import Counter
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from sentinel_agent.config import Settings
from sentinel_agent.postmortems.exporter import render_postmortem_markdown, render_postmortem_pdf
from sentinel_agent.postmortems.generator import PostmortemGenerator
from sentinel_agent.schemas import PostmortemRecord
from sentinel_agent.security import require_operator
from sentinel_agent.store import IncidentStore


def build_postmortems_router(
    *,
    settings: Settings | None = None,
    store: IncidentStore,
    generator: PostmortemGenerator,
) -> APIRouter:
    """Create FastAPI router for Incident Intelligence & Postmortem generation/exports."""
    cfg = settings or Settings()
    router = APIRouter()

    @router.post("/incidents/{incident_id}/postmortem", response_model=PostmortemRecord)
    async def generate_incident_postmortem(
        incident_id: str,
        request: Request,
    ) -> PostmortemRecord:
        require_operator(request, cfg)
        incident = store.get_incident(incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

        pm = generator.generate(
            incident=incident,
            audit_events=store.list_audit_events(incident_id),
            remediations=store.list_remediations(incident_id=incident_id),
            prs=store.list_github_prs(incident_id=incident_id),
            executions=store.list_executions(incident_id=incident_id),
        )
        store.save_postmortem(pm)
        store.append_audit_event(
            incident_id=incident_id,
            actor="postmortem-engine",
            action="postmortem_generated",
            detail=json.dumps({"postmortem_id": pm.postmortem_id, "mttr_seconds": pm.mttr_seconds}),
        )
        return pm

    @router.get("/postmortems", response_model=list[PostmortemRecord])
    async def list_postmortems(
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[PostmortemRecord]:
        return store.list_postmortems(limit=limit)

    @router.get("/incidents/{incident_id}/postmortem", response_model=PostmortemRecord)
    async def get_incident_postmortem(incident_id: str) -> PostmortemRecord:
        pm = store.get_postmortem_for_incident(incident_id)
        if pm is None:
            raise HTTPException(
                status_code=404,
                detail=f"No postmortem generated yet for incident '{incident_id}'.",
            )
        return pm

    @router.get("/incidents/{incident_id}/postmortem/export")
    async def export_incident_postmortem(
        incident_id: str,
        format: str = Query(default="md", pattern="^(md|pdf)$"),
    ) -> Response:
        pm = store.get_postmortem_for_incident(incident_id)
        if pm is None:
            raise HTTPException(
                status_code=404,
                detail=f"No postmortem generated yet for incident '{incident_id}'.",
            )
        if format == "pdf":
            pdf_bytes = render_postmortem_pdf(pm)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'attachment; filename="{incident_id}-postmortem.pdf"'
                },
            )
        md_text = render_postmortem_markdown(pm)
        return Response(
            content=md_text,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{incident_id}-postmortem.md"'},
        )

    @router.get("/postmortems/analytics")
    async def postmortem_analytics() -> dict[str, Any]:
        pms = store.list_postmortems(limit=200)
        incidents = store.list_incidents(limit=200)
        by_root = Counter(pm.root_cause_category for pm in pms)
        by_service = Counter(pm.service for pm in pms)
        mean_mttr = round(sum(pm.mttr_seconds for pm in pms) / len(pms), 2) if pms else 0.0
        return {
            "total_incidents": len(incidents),
            "total_postmortems": len(pms),
            "mean_mttr_seconds": mean_mttr,
            "by_root_cause": dict(by_root),
            "by_service": dict(by_service),
        }

    return router
