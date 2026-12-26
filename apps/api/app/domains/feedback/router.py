"""Customer Feedback Ingestion and Operational Correlation Router."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.evidence import Evidence, EvidenceType
from app.core.models.feedback import CustomerFeedback
from app.core.models.incident import Incident, IncidentEvent, IncidentEventType, IncidentStatus
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project, Service

logger = logging.getLogger(__name__)

router = APIRouter()


class FeedbackPublicSubmitRequest(BaseModel):
    project_id: uuid.UUID
    area: str = Field(..., max_length=255)  # e.g., "Checkout", "Authentication"
    severity: str = Field(default="degraded", max_length=50)  # minor, degraded, outage
    feedback_text: str = Field(..., min_length=3, max_length=5000)
    reporter_email: str | None = Field(default=None, max_length=255)
    service_slug: str | None = Field(default=None, max_length=255)
    metadata: dict[str, Any] | None = None


class FeedbackPublicSubmitResponse(BaseModel):
    status: str
    reference_id: uuid.UUID
    message: str


class FeedbackItemResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    service_id: uuid.UUID | None
    service_name: str | None
    incident_id: uuid.UUID | None
    incident_title: str | None
    area: str
    severity: str
    feedback_text: str
    reporter_email: str | None
    status: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


class FeedbackCorrelateRequest(BaseModel):
    incident_id: uuid.UUID | None = None
    status: str = Field(default="correlated")


@router.post(
    "/submit",
    response_model=FeedbackPublicSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Public customer problem submission mechanism",
)
async def submit_customer_feedback(
    payload: FeedbackPublicSubmitRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Safe, public-facing problem reporting endpoint for customer applications.

    Accepts problem reports, binds to project and active incidents without
    leaking ANY internal system telemetry or confidential engineering state.
    """
    proj_stmt = select(Project).where(Project.id == payload.project_id)
    proj_res = await db.execute(proj_stmt)
    project = proj_res.scalars().first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified project not found",
        )

    # Optional service resolution
    service = None
    if payload.service_slug:
        svc_stmt = select(Service).where(
            Service.org_id == project.org_id,
            Service.project_id == project.id,
            (Service.slug == payload.service_slug) | (Service.name == payload.service_slug),
        )
        svc_res = await db.execute(svc_stmt)
        service = svc_res.scalars().first()
        if service is None:
            raise HTTPException(404, "Service not found in the selected project")

    # Look for active incident in this project to correlate
    active_statuses = [
        IncidentStatus.TRIGGERED.value,
        IncidentStatus.ACKNOWLEDGED.value,
        IncidentStatus.INVESTIGATING.value,
    ]
    inc_stmt = (
        select(Incident)
        .where(
            Incident.org_id == project.org_id,
            Incident.project_id == project.id,
            Incident.status.in_(active_statuses),
        )
        .order_by(desc(Incident.created_at))
    )
    if service:
        inc_stmt = inc_stmt.where(Incident.service_id == service.id)

    inc_res = await db.execute(inc_stmt)
    active_incident = inc_res.scalars().first()

    now = datetime.now(UTC)

    feedback = CustomerFeedback(
        org_id=project.org_id,
        project_id=project.id,
        service_id=service.id if service else None,
        incident_id=active_incident.id if active_incident else None,
        area=payload.area,
        severity=payload.severity.lower(),
        feedback_text=payload.feedback_text,
        customer_email=payload.reporter_email,
        status="correlated" if active_incident else "new",
    )
    db.add(feedback)

    # If correlated to an active incident, record timeline event and evidence
    if active_incident:
        event = IncidentEvent(
            incident_id=active_incident.id,
            event_type=IncidentEventType.TIMELINE.value,
            source="customer_feedback",
            title=f"Customer Problem Report ({payload.area})",
            description=payload.feedback_text[:200],
            timestamp=now,
        )
        db.add(event)

        evidence = Evidence(
            org_id=project.org_id,
            incident_id=active_incident.id,
            service_id=service.id if service else None,
            evidence_type=EvidenceType.ALERT.value,
            source="customer_feedback",
            title=f"Customer Feedback - {payload.area}",
            content=(
                f"Customer reported failure in area: {payload.area}\n"
                f"Severity: {payload.severity}\n"
                f"Report Details:\n{payload.feedback_text}"
            ),
            reliability_score=0.85,
            timestamp=now,
        )
        db.add(evidence)

    await db.commit()
    await db.refresh(feedback)

    return FeedbackPublicSubmitResponse(
        status="received",
        reference_id=feedback.id,
        message="Thank you. Your report has been submitted to the engineering team.",
    )


@router.get(
    "",
    response_model=list[FeedbackItemResponse],
    summary="List customer feedback items for active project (internal engineering)",
)
async def list_feedback(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    service_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Retrieve submitted customer feedback scoped to the active project context."""
    status_filter = status
    stmt = (
        select(CustomerFeedback, Service.name, Incident.title)
        .outerjoin(
            Service,
            and_(
                Service.id == CustomerFeedback.service_id,
                Service.project_id == current_project.id,
                Service.org_id == current_org.id,
            ),
        )
        .outerjoin(
            Incident,
            and_(
                Incident.id == CustomerFeedback.incident_id,
                Incident.project_id == current_project.id,
                Incident.org_id == current_org.id,
            ),
        )
        .where(
            CustomerFeedback.org_id == current_org.id,
            CustomerFeedback.project_id == current_project.id,
        )
        .order_by(desc(CustomerFeedback.created_at))
        .limit(limit)
    )
    if service_id:
        stmt = stmt.where(CustomerFeedback.service_id == service_id)
    if status_filter:
        stmt = stmt.where(CustomerFeedback.status == status_filter.lower())

    items: list[FeedbackItemResponse] = []
    for f, svc_name, inc_title in await db.execute(stmt):
        items.append(
            FeedbackItemResponse(
                id=f.id,
                project_id=f.project_id,
                service_id=f.service_id,
                service_name=svc_name,
                incident_id=f.incident_id,
                incident_title=inc_title,
                area=f.area,
                severity=f.severity,
                feedback_text=f.feedback_text,
                reporter_email=f.customer_email,
                status=f.status,
                created_at=f.created_at,
            )
        )

    return items


@router.post(
    "/{feedback_id}/correlate",
    response_model=FeedbackItemResponse,
    summary="Associate feedback with an existing incident or update resolution status",
)
async def correlate_feedback(
    current_project: Annotated[Project, Depends(require_current_project)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    feedback_id: uuid.UUID,
    payload: FeedbackCorrelateRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Link customer feedback to an incident for complete evidence correlation."""
    stmt = select(CustomerFeedback).where(
        CustomerFeedback.id == feedback_id,
        CustomerFeedback.project_id == current_project.id,
        CustomerFeedback.org_id == current_org.id,
    )
    res = await db.execute(stmt)
    feedback = res.scalars().first()
    if not feedback:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback report not found in active organization",
        )

    if payload.incident_id:
        inc_stmt = select(Incident).where(
            Incident.id == payload.incident_id,
            Incident.project_id == current_project.id,
            Incident.org_id == current_org.id,
        )
        inc_res = await db.execute(inc_stmt)
        incident = inc_res.scalars().first()
        if not incident:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Incident not found in active organization",
            )
        feedback.incident_id = incident.id
        feedback.status = "correlated"

        # Add timeline event
        event = IncidentEvent(
            incident_id=incident.id,
            event_type=IncidentEventType.TIMELINE.value,
            source="customer_feedback",
            title=f"Linked Customer Feedback ({feedback.area})",
            description=feedback.feedback_text[:200],
            timestamp=datetime.now(UTC),
        )
        db.add(event)
    else:
        feedback.status = payload.status

    await db.commit()
    await db.refresh(feedback)

    return FeedbackItemResponse(
        id=feedback.id,
        project_id=feedback.project_id,
        service_id=feedback.service_id,
        service_name=None,
        incident_id=feedback.incident_id,
        incident_title=None,
        area=feedback.area,
        severity=feedback.severity,
        feedback_text=feedback.feedback_text,
        reporter_email=feedback.customer_email,
        status=feedback.status,
        created_at=feedback.created_at,
    )
