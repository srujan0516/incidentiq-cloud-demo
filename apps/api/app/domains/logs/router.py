"""Authenticated Application Log Ingestion API Router."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.evidence import Evidence, EvidenceType
from app.core.models.incident import Incident, IncidentEvent, IncidentEventType, IncidentStatus
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project, Service

logger = logging.getLogger(__name__)

router = APIRouter()


def utc_timestamp(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


class LogEntry(BaseModel):
    normalize_time = field_validator("timestamp")(utc_timestamp)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    severity: str = Field(default="INFO", max_length=20)  # INFO, WARN, ERROR, FATAL
    message: str = Field(..., min_length=1, max_length=5000)
    error_type: str | None = Field(default=None, max_length=255)
    stack_trace: str | None = Field(default=None, max_length=10000)
    trace_id: str | None = Field(default=None, max_length=128)
    environment: str | None = Field(default="production", max_length=50)
    metadata: dict[str, Any] | None = None


class LogIngestRequest(BaseModel):
    service_slug: str = Field(..., max_length=255)
    project_id: uuid.UUID | None = None
    logs: list[LogEntry] = Field(..., min_length=1, max_length=100)


class LogIngestResponse(BaseModel):
    status: str
    received_count: int
    errors_recorded: int
    correlated_incident_id: uuid.UUID | None = None


class LogSummaryItem(BaseModel):
    normalize_time = field_validator("timestamp")(utc_timestamp)
    id: uuid.UUID
    service_id: uuid.UUID
    service_name: str
    severity: str
    title: str
    content: str
    timestamp: datetime
    incident_id: uuid.UUID | None = None


@router.post(
    "/ingest",
    response_model=LogIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest application logs from runtime or observability agents",
)
async def ingest_logs(
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    payload: LogIngestRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Normalize and persist application runtime logs for incident investigation."""
    if payload.project_id is not None and payload.project_id != current_project.id:
        raise HTTPException(409, "Log project does not match the selected project")
    svc_query = select(Service).where(
        Service.org_id == current_org.id,
        Service.project_id == current_project.id,
        (Service.slug == payload.service_slug) | (Service.name == payload.service_slug),
    )

    res = await db.execute(svc_query)
    service = res.scalars().first()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service '{payload.service_slug}' not found in active project or organization",
        )

    # Check for an active incident for this service to correlate
    active_statuses = [
        IncidentStatus.TRIGGERED.value,
        IncidentStatus.ACKNOWLEDGED.value,
        IncidentStatus.INVESTIGATING.value,
    ]
    inc_stmt = (
        select(Incident)
        .where(
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
            Incident.service_id == service.id,
            Incident.status.in_(active_statuses),
        )
        .order_by(desc(Incident.created_at))
    )
    inc_res = await db.execute(inc_stmt)
    active_incident = inc_res.scalars().first()

    errors_recorded = 0
    now = datetime.now(UTC)

    for log in payload.logs:
        sev = log.severity.strip().upper()
        if sev == "WARNING":
            sev = "WARN"
        if sev in ("ERROR", "CRITICAL", "FATAL", "WARN"):
            errors_recorded += 1
            content_lines = [
                f"[{sev}] {log.message}",
            ]
            if log.error_type:
                content_lines.append(f"Exception: {log.error_type}")
            if log.trace_id:
                content_lines.append(f"Trace ID: {log.trace_id}")
            if log.stack_trace:
                content_lines.append(f"Stack Trace:\n{log.stack_trace[:2000]}")

            evidence = Evidence(
                org_id=current_org.id,
                service_id=service.id,
                incident_id=active_incident.id if active_incident else None,
                evidence_type=EvidenceType.LOG.value,
                source="log_ingestion",
                title=f"Application {sev} Log: {service.name}",
                content="\n".join(content_lines),
                structured_data={
                    "severity": sev,
                    "trace_id": log.trace_id,
                    "error_type": log.error_type,
                    "environment": log.environment,
                    "metadata": log.metadata,
                },
                reliability_score=0.90 if sev != "WARN" else 0.70,
                timestamp=log.timestamp or now,
            )
            db.add(evidence)

            if active_incident and sev != "WARN":
                event = IncidentEvent(
                    incident_id=active_incident.id,
                    event_type=IncidentEventType.LOG.value,
                    source="log_ingestion",
                    title=f"Error Log Captured on {service.name}",
                    description=log.message[:250],
                    timestamp=log.timestamp or now,
                )
                db.add(event)

    await db.commit()

    return LogIngestResponse(
        status="ingested",
        received_count=len(payload.logs),
        errors_recorded=errors_recorded,
        correlated_incident_id=active_incident.id if active_incident else None,
    )


@router.get(
    "",
    response_model=list[LogSummaryItem],
    summary="List recent ingested log evidence for project or service",
)
async def list_recent_errors(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    service_id: uuid.UUID | None = None,
):
    """Retrieve recent log evidence without loading embedding vectors."""
    stmt = (
        select(
            Evidence.id,
            Evidence.service_id,
            Service.name,
            Evidence.structured_data,
            Evidence.title,
            Evidence.content,
            Evidence.timestamp,
            Evidence.incident_id,
        )
        .join(Evidence.service)
        .where(
            Evidence.org_id == current_org.id,
            Service.org_id == current_org.id,
            Service.project_id == current_project.id,
            Evidence.evidence_type == EvidenceType.LOG.value,
        )
        .order_by(desc(Evidence.timestamp), desc(Evidence.id))
    )
    if service_id:
        stmt = stmt.where(Evidence.service_id == service_id)

    items: list[LogSummaryItem] = []
    for r in await db.execute(stmt.limit(limit)):
        # Older ingested logs recorded the level in the message prefix only.
        level = r.structured_data.get("severity") if isinstance(r.structured_data, dict) else None
        if not level and r.content.startswith("["):
            level = r.content[1:].partition("]")[0]
        if not level and r.title.startswith("Application "):
            level = r.title.split(" ")[1]
        level = str(level).strip().upper()
        if level == "WARNING":
            level = "WARN"
        items.append(
            LogSummaryItem(
                id=r.id,
                service_id=r.service_id,
                service_name=r.name,
                severity=level
                if level in {"WARN", "INFO", "ERROR", "CRITICAL", "FATAL"}
                else "UNKNOWN",
                title=r.title,
                content=r.content,
                timestamp=r.timestamp,
                incident_id=r.incident_id,
            )
        )

    return items
