"""Incident Ingestion Webhook and REST Router."""

from secrets import compare_digest
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.config import settings
from app.core.db.session import get_db
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project
from app.integrations.ingestion.adapters.alertmanager import AlertmanagerAdapter
from app.integrations.ingestion.adapters.generic import GenericWebhookAdapter
from app.integrations.ingestion.service import process_normalized_alerts

router = APIRouter()
alertmanager_adapter = AlertmanagerAdapter()
generic_adapter = GenericWebhookAdapter()


@router.post(
    "/alertmanager",
    summary="Prometheus Alertmanager Webhook",
    description="Ingests alerts from Prometheus Alertmanager, normalizes severities, and groups by fingerprint.",
)
async def alertmanager_webhook(
    payload: dict[str, Any],
    db: Annotated[AsyncSession, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
    org_slug: Annotated[str | None, Query(alias="org")] = None,
    project_slug: Annotated[str | None, Query(alias="project")] = None,
):
    """Receive and process Prometheus Alertmanager webhook scoped to a target organization and project."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "A project receiver token is required")
    if not org_slug:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'org' query parameter. Example: /alertmanager?org=my-team&project=ecommerce",
        )

    stmt = select(Organization).where(Organization.slug == org_slug)
    res = await db.execute(stmt)
    org = res.scalars().first()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target organization '{org_slug}' not found",
        )

    project_id = None
    if project_slug:
        proj_stmt = select(Project).where(
            Project.org_id == org.id,
            Project.slug == project_slug,
        )
        proj_res = await db.execute(proj_stmt)
        proj = proj_res.scalars().first()
        if proj:
            project_id = proj.id
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target project '{project_slug}' not found",
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required 'project' query parameter",
        )

    token = settings.ALERTMANAGER_TOKENS.get(str(project_id))
    if not token or not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(403, "Invalid project receiver token")
    batch = payload.get("alerts")
    if not isinstance(batch, list) or not 1 <= len(batch) <= 100:
        raise HTTPException(422, "Expected 1 to 100 alerts")
    try:
        normalized_alerts = alertmanager_adapter.parse(payload)
    except (TypeError, ValueError, AttributeError) as exc:
        raise HTTPException(422, "Malformed Alertmanager batch") from exc
    incidents = await process_normalized_alerts(
        db, org.id, normalized_alerts, project_id=project_id
    )

    return {
        "status": "success",
        "alerts_received": len(normalized_alerts),
        "incidents_affected": len(incidents),
        "incident_ids": [str(inc.id) for inc in incidents],
    }


@router.post(
    "/ingest",
    summary="Generic Incident REST Ingestion",
    description="Direct REST endpoint to trigger or record an incident alert.",
)
async def generic_ingest(
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    payload: dict[str, Any],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
):
    """Ingest generic alert payload for current tenant organization and project."""
    normalized = generic_adapter.parse(payload)
    incidents = await process_normalized_alerts(
        db, current_org.id, normalized, project_id=current_project.id
    )

    return {
        "status": "success",
        "incidents": [
            {
                "id": inc.id,
                "title": inc.title,
                "severity": inc.severity,
                "status": inc.status,
            }
            for inc in incidents
        ],
    }
