"""Incident Management API Router."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import (
    get_current_org,
    get_current_user,
    require_current_project,
    require_role,
)
from app.core.db.session import get_db
from app.core.models.incident import Incident, IncidentEvent, IncidentEventType, IncidentStatus
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project, Service
from app.core.models.rca import IncidentRCA

router = APIRouter()


class IncidentStatusUpdateRequest(BaseModel):
    status: str = Field(
        ..., description="triggered, acknowledged, investigating, mitigated, resolved"
    )
    notes: str | None = None


class IncidentEventResponse(BaseModel):
    id: uuid.UUID
    event_type: str
    source: str
    title: str
    description: str | None
    payload: dict[str, Any] | None
    timestamp: datetime


class IncidentDetailResponse(BaseModel):
    id: uuid.UUID
    incident_code: str = Field(default="")
    org_id: uuid.UUID
    project_id: uuid.UUID | None
    service_id: uuid.UUID | None
    service_name: str | None = None
    title: str
    description: str | None
    severity: str
    status: str
    source: str
    source_started_at: datetime | None
    external_id: str | None
    correlation_id: str | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    events: list[IncidentEventResponse]
    similar_incidents_count: int = 0
    merged_incident_ids: list[str] = Field(default_factory=list)
    probable_root_cause: str | None = None
    solution: str | None = None


class IncidentSummaryResponse(BaseModel):
    id: uuid.UUID
    incident_code: str = Field(default="")
    org_id: uuid.UUID
    service_id: uuid.UUID | None
    service_name: str | None = None
    title: str
    description: str | None
    severity: str
    status: str
    source: str
    created_at: datetime
    events_count: int = 0
    similar_incidents_count: int = 0
    merged_incident_ids: list[str] = Field(default_factory=list)
    probable_root_cause: str | None = None
    solution: str | None = None


@router.get(
    "",
    response_model=list[IncidentSummaryResponse],
    summary="List incidents for current project",
)
async def list_incidents(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 250,
    offset: Annotated[int, Query(ge=0)] = 0,
    severity_filter: Annotated[str | None, Query(alias="severity")] = None,
    service_id: uuid.UUID | None = None,
):
    """List all incidents filtered by active tenant organization and project with optional status and severity filters."""
    # Return one row per incident. The timeline and RCA history stay on the
    # detail route, even when an incident contains thousands of events.
    events = (
        select(func.count(IncidentEvent.id))
        .where(IncidentEvent.incident_id == Incident.id)
        .correlate(Incident)
        .scalar_subquery()
    )
    resolution = (
        select(IncidentEvent.description)
        .where(
            IncidentEvent.incident_id == Incident.id,
            IncidentEvent.title.ilike("%resolved%"),
            IncidentEvent.description != "",
        )
        .order_by(IncidentEvent.timestamp, IncidentEvent.id)
        .limit(1)
        .correlate(Incident)
        .scalar_subquery()
    )
    latest_rca = (
        select(IncidentRCA.id)
        .where(IncidentRCA.incident_id == Incident.id, IncidentRCA.org_id == current_org.id)
        .order_by(IncidentRCA.created_at.desc(), IncidentRCA.id.desc())
        .limit(1)
        .correlate(Incident)
        .scalar_subquery()
    )
    query = (
        select(
            Incident,
            Service.name,
            events,
            resolution,
            IncidentRCA.probable_root_cause,
            IncidentRCA.immediate_remediation,
        )
        .select_from(Incident)
        .outerjoin(
            Service,
            and_(
                Service.id == Incident.service_id,
                Service.org_id == current_org.id,
                Service.project_id == current_project.id,
            ),
        )
        .outerjoin(IncidentRCA, IncidentRCA.id == latest_rca)
        .where(Incident.org_id == current_org.id)
        .order_by(Incident.created_at.desc(), Incident.id.desc())
    )
    query = query.where(Incident.project_id == current_project.id)

    if service_id:
        query = query.where(Incident.service_id == service_id)
    if status_filter == "open":
        query = query.where(Incident.status != "resolved")
    elif status_filter:
        query = query.where(Incident.status == status_filter.lower())
    if severity_filter:
        query = query.where(Incident.severity == severity_filter.upper())

    res = await db.execute(query.limit(limit).offset(offset))
    items: list[IncidentSummaryResponse] = []
    for inc, svc_name, event_count, note, cause, remediation in res:
        code = f"INC-{str(inc.id)[:6].upper()}"
        solution = note.replace("Note: ", "").strip() if note else None
        if not solution and remediation:
            solution = "; ".join(remediation[:2])

        items.append(
            IncidentSummaryResponse(
                id=inc.id,
                incident_code=code,
                org_id=inc.org_id,
                service_id=inc.service_id,
                service_name=svc_name,
                title=inc.title,
                description=inc.description,
                severity=inc.severity,
                status=inc.status,
                source=inc.source,
                created_at=inc.created_at,
                events_count=event_count,
                probable_root_cause=cause,
                solution=solution,
            )
        )

    return items


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailResponse,
    summary="Get incident details with chronological timeline events",
)
async def get_incident(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Retrieve detailed incident record with full chronological event timeline."""
    stmt = (
        select(Incident)
        .where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .options(
            selectinload(Incident.events),
            selectinload(Incident.service),
            selectinload(Incident.rcas),
        )
    )
    res = await db.execute(stmt)
    incident = res.scalars().first()

    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    code = f"INC-{str(incident.id)[:6].upper()}"
    svc_name = incident.service.name if incident.service else None
    rca = incident.rcas[0] if incident.rcas else None

    solution = None
    for ev in incident.events:
        if "RESOLVED" in (ev.title or "").upper() and ev.description:
            solution = ev.description.replace("Note: ", "").strip()
            break
    if not solution and rca and rca.immediate_remediation:
        solution = "; ".join(rca.immediate_remediation[:2])

    # Find similar incidents across project
    merged_stmt = select(Incident.id).where(
        Incident.org_id == current_org.id,
        Incident.project_id == incident.project_id,
        Incident.id != incident.id,
        Incident.service_id == incident.service_id,
    )
    merged_res = await db.execute(merged_stmt)
    merged_ids = [str(mid) for mid in merged_res.scalars().all()]

    return IncidentDetailResponse(
        id=incident.id,
        incident_code=code,
        org_id=incident.org_id,
        project_id=incident.project_id,
        service_id=incident.service_id,
        service_name=svc_name,
        title=incident.title,
        description=incident.description,
        severity=incident.severity,
        status=incident.status,
        source=incident.source,
        external_id=incident.external_id,
        source_started_at=incident.source_started_at,
        correlation_id=incident.correlation_id,
        acknowledged_at=incident.acknowledged_at,
        resolved_at=incident.resolved_at,
        created_at=incident.created_at,
        events=[
            IncidentEventResponse(
                id=ev.id,
                event_type=ev.event_type,
                source=ev.source,
                title=ev.title,
                description=ev.description,
                payload=ev.payload,
                timestamp=ev.timestamp,
            )
            for ev in incident.events
        ],
        similar_incidents_count=len(merged_ids),
        merged_incident_ids=merged_ids,
        probable_root_cause=rca.probable_root_cause if rca else None,
        solution=solution,
    )


@router.patch(
    "/{incident_id}/status",
    response_model=IncidentSummaryResponse,
    summary="Update incident lifecycle status",
)
async def update_incident_status(
    incident_id: uuid.UUID,
    payload: IncidentStatusUpdateRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Acknowledge, investigate, mitigate, or resolve an incident and record the status transition."""
    stmt = (
        select(Incident)
        .where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .with_for_update()
    )
    res = await db.execute(stmt)
    incident = res.scalars().first()

    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    new_status = payload.status.lower()
    lifecycle = [item.value for item in IncidentStatus]
    if new_status not in lifecycle:
        raise HTTPException(status_code=422, detail="Invalid incident state")
    if lifecycle.index(new_status) <= lifecycle.index(incident.status):
        raise HTTPException(
            status_code=409, detail="Incident already advanced. Refresh before updating."
        )
    now = datetime.now(UTC)
    incident.status = new_status

    if new_status == IncidentStatus.ACKNOWLEDGED.value and not incident.acknowledged_at:
        incident.acknowledged_at = now
    elif new_status == IncidentStatus.RESOLVED.value:
        incident.resolved_at = now

    # Append timeline audit entry
    note_msg = f" Note: {payload.notes}" if payload.notes else ""
    event = IncidentEvent(
        incident_id=incident.id,
        event_type=IncidentEventType.TIMELINE.value,
        source="user_action",
        title=f"Incident status changed to {new_status.upper()} by {current_user.full_name}",
        description=note_msg.strip(),
        timestamp=now,
    )
    db.add(event)
    if new_status == IncidentStatus.RESOLVED.value:
        from app.integrations.notifications.service import notification_service

        await notification_service.notify_incident_resolved(incident=incident, db=db)

    # Closing a ticket does not verify the model's diagnosis.
    await db.commit()
    await db.refresh(incident)
    return IncidentSummaryResponse(
        id=incident.id,
        org_id=incident.org_id,
        service_id=incident.service_id,
        title=incident.title,
        description=incident.description,
        severity=incident.severity,
        status=incident.status,
        source=incident.source,
        created_at=incident.created_at,
        events_count=1,
    )


@router.get(
    "/{incident_id}/timeline",
    response_model=list[IncidentEventResponse],
    summary="Get full chronological incident timeline",
)
async def get_incident_timeline(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Retrieve full ordered chronological timeline for an incident."""
    stmt = (
        select(IncidentEvent)
        .join(Incident, IncidentEvent.incident_id == Incident.id)
        .where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .order_by(IncidentEvent.timestamp.asc())
    )
    res = await db.execute(stmt)
    events = res.scalars().all()

    return [
        IncidentEventResponse(
            id=ev.id,
            event_type=ev.event_type,
            source=ev.source,
            title=ev.title,
            description=ev.description,
            payload=ev.payload,
            timestamp=ev.timestamp,
        )
        for ev in events
    ]


@router.get(
    "/{incident_id}/correlations",
    summary="Get changes and deployments correlated with this incident",
)
async def get_incident_correlations(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Find deployments and PR changes temporally proximate to the incident."""
    stmt = select(Incident).where(
        Incident.id == incident_id,
        Incident.org_id == current_org.id,
        Incident.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    incident = res.scalars().first()

    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    from app.ai.correlation.service import CorrelationService

    return await CorrelationService.find_correlated_changes(db, incident)


@router.post(
    "/scenarios/{scenario_id}/seed",
    summary="Seed a realistic synthetic incident scenario",
)
async def seed_scenario_endpoint(
    scenario_id: str,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    _user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Instantiate a reproducible synthetic scenario for testing and evaluation."""
    from app.core.config import settings
    from app.workflows.scenarios.catalog import seed_synthetic_scenario

    if not settings.is_development:
        raise HTTPException(status_code=404, detail="Scenario seeding unavailable")
    target_pid = current_project.id
    try:
        incident = await seed_synthetic_scenario(
            db=db,
            org_id=current_org.id,
            scenario_id=scenario_id,
            project_id=target_pid,
        )
        return {
            "status": "success",
            "message": f"Seeded synthetic scenario '{scenario_id}'",
            "incident_id": str(incident.id),
            "id": str(incident.id),
            "title": incident.title,
        }
    except ValueError as val_err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(val_err))


@router.get(
    "/{incident_id}/similar",
    summary="Retrieve similar historical incidents for active incident",
)
async def get_similar_incidents(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Find past resolved incidents with similar characteristics."""
    stmt = select(Incident).where(
        Incident.id == incident_id,
        Incident.org_id == current_org.id,
        Incident.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    incident = res.scalars().first()

    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    from app.domains.incidents.historical import HistoricalIncidentService

    svc = HistoricalIncidentService()
    return await svc.find_similar_historical_incidents(db, current_org.id, incident)
