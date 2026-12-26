"""Reporting API Router for Incident Postmortems and Change Risk Reports."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import get_current_org, require_current_project
from app.core.db.session import get_db
from app.core.models.incident import Incident, IncidentEvent
from app.core.models.knowledge import EngineeringKnowledge
from app.core.models.notification import NotificationDelivery
from app.core.models.organization import Organization
from app.core.models.project import Project, Repository, Service
from app.core.models.pull_request import PullRequest
from app.core.models.rca import IncidentRCA
from app.domains.reports.service import IncidentHistory, ReportService

router = APIRouter()
report_service = ReportService()


class ReportSummaryItem(BaseModel):
    incident_id: uuid.UUID
    title: str
    severity: str
    status: str
    service_name: str
    created_at: datetime
    source_started_at: datetime | None = None
    acknowledged_at: datetime | None = None
    escalated_at: datetime | None = None
    recovery_observation: str | None = None
    resolved_at: datetime | None
    has_rca: bool
    probable_root_cause: str | None = None
    solution: str | None = None
    remediation_steps: list[str] | None = None
    is_indexed_in_memory: bool = False
    delivery_counts: dict[str, int] = Field(default_factory=dict)
    overlap_group: uuid.UUID | None = None


def mark_overlaps(items: list[ReportSummaryItem], now: datetime) -> None:
    """Group the displayed sample for review. Never merge incidents or suppress alerts.

    A group shares a nonempty intersection of all open intervals. Cap the
    opening spread so a long-running incident cannot absorb a whole day.
    """

    def utc(t: datetime) -> datetime:
        return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)

    first = None
    until = now
    for item in sorted(items, key=lambda row: (utc(row.created_at), row.incident_id)):
        start = utc(item.created_at)
        if item.status == "resolved" and item.resolved_at is None:
            continue
        end = min(utc(item.resolved_at), now) if item.resolved_at else now
        if start >= end:
            continue
        if first is None or start >= until:
            first = item
            until = min(end, start + timedelta(minutes=2))
        else:
            until = min(until, end)
            first.overlap_group = item.overlap_group = first.incident_id


@router.get(
    "/summary",
    response_model=list[ReportSummaryItem],
    summary="List available incident postmortems for active tenant",
)
async def list_available_reports(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """List all incidents eligible for postmortem reporting with causes and solutions."""
    stmt = (
        select(Incident)
        .where(Incident.org_id == current_org.id, Incident.project_id == current_project.id)
        .options(
            selectinload(Incident.service).load_only(Service.name),
            selectinload(Incident.rcas).load_only(
                IncidentRCA.status,
                IncidentRCA.probable_root_cause,
                IncidentRCA.immediate_remediation,
            ),
            selectinload(
                Incident.events.and_(IncidentEvent.source.in_(("synthetic_prober", "user_action")))
            ).load_only(
                IncidentEvent.event_type,
                IncidentEvent.timestamp,
                IncidentEvent.title,
                IncidentEvent.description,
                IncidentEvent.source,
            ),
        )
        .order_by(desc(Incident.created_at), desc(Incident.id))
        .limit(50)
    )
    res = await db.execute(stmt)
    incidents = res.scalars().all()
    if not incidents:
        return []

    items: list[ReportSummaryItem] = []
    incident_ids = [i.id for i in incidents]
    counts: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)
    delivery = NotificationDelivery
    delivery_query = (
        select(delivery.incident_id, delivery.state, func.count())
        .where(delivery.project_id == current_project.id, delivery.incident_id.in_(incident_ids))
        .group_by(delivery.incident_id, delivery.state)
    )
    for incident_id, state, count in await db.execute(delivery_query):
        counts[incident_id][state] = count
    indexed = set(
        await db.scalars(
            select(EngineeringKnowledge.incident_id).where(
                EngineeringKnowledge.org_id == current_org.id,
                EngineeringKnowledge.project_id == current_project.id,
                EngineeringKnowledge.incident_id.in_(incident_ids),
            )
        )
    )
    for inc in incidents:
        history = IncidentHistory(inc)
        rca = history.rca

        items.append(
            ReportSummaryItem(
                incident_id=inc.id,
                title=inc.title,
                severity=inc.severity,
                status=inc.status,
                service_name=inc.service.name if inc.service else "Unassigned",
                created_at=inc.created_at,
                source_started_at=inc.source_started_at,
                acknowledged_at=inc.acknowledged_at,
                escalated_at=history.escalation.timestamp if history.escalation else None,
                recovery_observation=history.recovery.description if history.recovery else None,
                resolved_at=history.resolved_at,
                has_rca=rca is not None,
                probable_root_cause=rca.probable_root_cause if rca else None,
                solution=history.solution,
                remediation_steps=rca.immediate_remediation if rca else None,
                is_indexed_in_memory=inc.id in indexed,
                delivery_counts=counts[inc.id],
            )
        )

    mark_overlaps(items, datetime.now(UTC))
    return items


@router.get(
    "/incidents/{incident_id}/markdown",
    summary="Export structured incident postmortem as GitHub-flavored Markdown",
)
async def export_incident_markdown(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_project: Annotated[Project, Depends(require_current_project)],
):
    """Download clean Markdown incident postmortem with evidence citations and action checklists."""
    if not await db.scalar(
        select(Incident.id).where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
    ):
        raise HTTPException(404, "Unknown project incident")
    try:
        md_content = await report_service.generate_incident_postmortem_markdown(
            db=db,
            org_id=current_org.id,
            incident_id=incident_id,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    filename = f"postmortem-{incident_id}.md"
    return Response(
        content=md_content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/incidents/{incident_id}/html",
    response_class=HTMLResponse,
    summary="Render printable, styled HTML incident postmortem",
)
async def view_incident_printable_html(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_project: Annotated[Project, Depends(require_current_project)],
):
    """View self-contained printable HTML postmortem with embedded @media print styles."""
    if not await db.scalar(
        select(Incident.id).where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
    ):
        raise HTTPException(404, "Unknown project incident")
    try:
        html_content = await report_service.generate_incident_postmortem_html(
            db=db,
            org_id=current_org.id,
            incident_id=incident_id,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    return HTMLResponse(
        content=html_content,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
        },
    )


@router.get(
    "/changes/{pr_id}/markdown",
    summary="Export PR Change Risk Report as Markdown",
)
async def export_change_risk_markdown(
    pr_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_project: Annotated[Project, Depends(require_current_project)],
):
    """Download PR Change Risk evaluation report in Markdown format."""
    if not await db.scalar(
        select(PullRequest.id)
        .join(PullRequest.repository)
        .where(
            PullRequest.id == pr_id,
            PullRequest.org_id == current_org.id,
            Repository.project_id == current_project.id,
        )
    ):
        raise HTTPException(404, "Unknown project pull request")
    try:
        md_content = await report_service.generate_change_risk_markdown(
            db=db,
            org_id=current_org.id,
            pr_id=pr_id,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pull request not found in active organization",
        )

    filename = f"risk-report-{pr_id}.md"
    return Response(
        content=md_content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
