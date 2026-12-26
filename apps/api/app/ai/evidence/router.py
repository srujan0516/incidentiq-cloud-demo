"""Incident Evidence API Router."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings.factory import get_embedding_provider
from app.ai.evidence.normalizer import sanitize_untrusted_text
from app.core.auth.dependencies import (
    get_current_org,
    get_current_user,
    require_current_project,
    require_role,
)
from app.core.db.session import get_db
from app.core.models.evidence import Evidence, EvidenceType
from app.core.models.incident import Incident
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project

router = APIRouter()


class EvidenceCreateRequest(BaseModel):
    title: str = Field(..., max_length=500)
    content: str
    evidence_type: str = Field(default=EvidenceType.LOG.value)
    source: str = Field(default="manual")
    reliability_score: float = Field(default=0.8, ge=0.0, le=1.0)
    structured_data: dict[str, Any] | None = None


class EvidenceResponseModel(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID | None
    service_id: uuid.UUID | None
    evidence_type: str
    source: str
    title: str
    content: str
    reliability_score: float
    timestamp: datetime
    structured_data: dict[str, Any] | None


@router.get(
    "/{incident_id}/evidence",
    response_model=list[EvidenceResponseModel],
    summary="List all evidence items attached to an incident",
)
async def list_incident_evidence(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Retrieve all chronological evidence records linked to this incident."""
    stmt = (
        select(Evidence)
        .join(Incident)
        .where(
            Evidence.incident_id == incident_id,
            Evidence.org_id == current_org.id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .order_by(Evidence.timestamp.asc())
    )
    res = await db.execute(stmt)
    records = res.scalars().all()

    return [
        EvidenceResponseModel(
            id=e.id,
            incident_id=e.incident_id,
            service_id=e.service_id,
            evidence_type=e.evidence_type,
            source=e.source,
            title=e.title,
            content=e.content,
            reliability_score=e.reliability_score,
            timestamp=e.timestamp,
            structured_data=e.structured_data,
        )
        for e in records
    ]


@router.post(
    "/{incident_id}/evidence",
    response_model=EvidenceResponseModel,
    summary="Record a manual evidence item for an incident",
)
async def create_incident_evidence(
    incident_id: uuid.UUID,
    payload: EvidenceCreateRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    _user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Add a verified evidence observation or log snippet to an incident."""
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

    sanitized_content = sanitize_untrusted_text(payload.content)
    provider = get_embedding_provider()
    try:
        embedding = await provider.embed_text(f"{payload.title}\n{sanitized_content}")
    except RuntimeError:
        # Preserve the observation during model outages.
        embedding = None

    evidence = Evidence(
        org_id=current_org.id,
        incident_id=incident.id,
        service_id=incident.service_id,
        evidence_type=payload.evidence_type,
        source=payload.source,
        title=payload.title,
        content=sanitized_content,
        reliability_score=payload.reliability_score,
        structured_data=payload.structured_data or {},
        embedding=embedding,
        timestamp=datetime.now(UTC),
    )
    db.add(evidence)
    await db.commit()
    await db.refresh(evidence)

    return EvidenceResponseModel(
        id=evidence.id,
        incident_id=evidence.incident_id,
        service_id=evidence.service_id,
        evidence_type=evidence.evidence_type,
        source=evidence.source,
        title=evidence.title,
        content=evidence.content,
        reliability_score=evidence.reliability_score,
        timestamp=evidence.timestamp,
        structured_data=evidence.structured_data,
    )
