"""Incident RCA API Router."""

import logging
import uuid
from typing import Annotated, Any

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.rag.pipeline import RAGInvestigationPipeline
from app.core.auth.dependencies import (
    get_current_org,
    get_current_user,
    require_current_project,
    require_role,
)
from app.core.db.session import get_db
from app.core.models.incident import Incident
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project
from app.core.models.rca import IncidentRCA, RCAStatus

router = APIRouter()


class RCAResponseModel(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    org_id: uuid.UUID
    status: str
    summary: str
    impact: str
    timeline_interpretation: str
    root_cause_candidates: list[dict[str, Any]] | None
    probable_root_cause: str
    supporting_evidence_ids: list[str] | None
    contradicting_evidence_ids: list[str] | None
    affected_services: list[str] | None
    related_deployment_id: uuid.UUID | None
    confidence_score: float
    confidence_factors: dict[str, Any] | None
    uncertainty_notes: str | None
    immediate_remediation: list[str] | None
    long_term_prevention: list[str] | None
    validation_steps: list[str] | None


@router.post(
    "/{incident_id}/generate",
    response_model=RCAResponseModel,
    summary="Generate evidence-grounded AI Root Cause Analysis",
)
async def generate_rca(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    _user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Execute focused RAG pipeline to generate structured, evidence-grounded RCA."""
    stmt = (
        select(Incident)
        .where(
            Incident.id == incident_id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .options(selectinload(Incident.service))
    )
    res = await db.execute(stmt)
    incident = res.scalars().first()

    if not incident:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found in active organization",
        )

    pipeline = RAGInvestigationPipeline()
    rca = await pipeline.investigate_incident(db=db, incident=incident)

    if rca.status == RCAStatus.COMPLETED.value:
        from app.integrations.notifications.service import notification_service

        await notification_service.notify_rca_completed(incident=incident, rca=rca, db=db)
        await db.commit()

    return RCAResponseModel(
        id=rca.id,
        incident_id=rca.incident_id,
        org_id=rca.org_id,
        status=rca.status,
        summary=rca.summary,
        impact=rca.impact,
        timeline_interpretation=rca.timeline_interpretation,
        root_cause_candidates=rca.root_cause_candidates,
        probable_root_cause=rca.probable_root_cause,
        supporting_evidence_ids=rca.supporting_evidence_ids,
        contradicting_evidence_ids=rca.contradicting_evidence_ids,
        affected_services=rca.affected_services,
        related_deployment_id=rca.related_deployment_id,
        confidence_score=rca.confidence_score,
        confidence_factors=rca.confidence_factors,
        uncertainty_notes=rca.uncertainty_notes,
        immediate_remediation=rca.immediate_remediation,
        long_term_prevention=rca.long_term_prevention,
        validation_steps=rca.validation_steps,
    )


@router.get(
    "/{incident_id}",
    response_model=RCAResponseModel,
    summary="Get latest RCA for incident",
)
async def get_latest_rca(
    incident_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Retrieve the latest Root Cause Analysis record for an incident."""
    stmt = (
        select(IncidentRCA)
        .join(Incident)
        .where(
            IncidentRCA.incident_id == incident_id,
            IncidentRCA.org_id == current_org.id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
        .order_by(IncidentRCA.created_at.desc())
    )
    res = await db.execute(stmt)
    rca = res.scalars().first()

    if not rca:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No RCA found for this incident. Trigger generation via POST /rca/generate",
        )

    return RCAResponseModel(
        id=rca.id,
        incident_id=rca.incident_id,
        org_id=rca.org_id,
        status=rca.status,
        summary=rca.summary,
        impact=rca.impact,
        timeline_interpretation=rca.timeline_interpretation,
        root_cause_candidates=rca.root_cause_candidates,
        probable_root_cause=rca.probable_root_cause,
        supporting_evidence_ids=rca.supporting_evidence_ids,
        contradicting_evidence_ids=rca.contradicting_evidence_ids,
        affected_services=rca.affected_services,
        related_deployment_id=rca.related_deployment_id,
        confidence_score=rca.confidence_score,
        confidence_factors=rca.confidence_factors,
        uncertainty_notes=rca.uncertainty_notes,
        immediate_remediation=rca.immediate_remediation,
        long_term_prevention=rca.long_term_prevention,
        validation_steps=rca.validation_steps,
    )
