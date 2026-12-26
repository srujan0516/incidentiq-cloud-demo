"""Engineering Memory and Institutional Knowledge API Router."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.knowledge.service import KnowledgeService
from app.ai.vector_search.service import VectorSearchService
from app.core.auth.dependencies import (
    get_current_org,
    get_current_user,
    require_current_project,
    require_role,
)
from app.core.db.session import get_db
from app.core.models.evidence import Evidence
from app.core.models.incident import Incident
from app.core.models.knowledge import EngineeringKnowledge, KnowledgeCategory, VerificationStatus
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project, Service
from app.core.models.rca import IncidentRCA, RCAStatus

router = APIRouter()


class KnowledgeCreateRequest(BaseModel):
    title: str = Field(..., max_length=500)
    summary: str
    category: str = Field(default=KnowledgeCategory.PATTERN.value)
    service_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    metadata: dict[str, Any] | None = None


class KnowledgeVerifyRequest(BaseModel):
    status: Literal["verified", "unverified"] = "verified"


class KnowledgeItemResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    project_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
    incident_code: str | None = None
    title: str
    summary: str
    category: str
    verification_status: str
    verified_by_user_id: uuid.UUID | None = None
    created_at: datetime
    similarity: float | None = None
    service_name: str | None = None
    probable_root_cause: str | None = None
    solution: str | None = None
    status: str | None = None


@router.get(
    "",
    response_model=list[KnowledgeItemResponse],
    summary="Search or list institutional engineering memories",
)
async def list_knowledge(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[str | None, Query(description="Semantic search query")] = None,
    category: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(le=50)] = 30,
):
    """Retrieve verified engineering knowledge, runbooks, and historical incident patterns."""
    if q:
        try:
            raw_results = await VectorSearchService().search_knowledge(
                db=db,
                org_id=current_org.id,
                project_id=current_project.id,
                query_text=q,
                category=category,
                limit=limit,
            )
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Semantic search unavailable")
        return [
            KnowledgeItemResponse(
                id=uuid.UUID(r["id"]),
                project_id=current_project.id,
                org_id=current_org.id,
                service_id=None,
                incident_id=uuid.UUID(r["incident_id"]) if r.get("incident_id") else None,
                incident_code=r.get("metadata", {}).get("incident_code")
                if isinstance(r.get("metadata"), dict)
                else None,
                title=r["title"],
                summary=r["summary"],
                category=r["category"],
                verification_status=r["verification_status"],
                verified_by_user_id=None,
                created_at=datetime.fromisoformat(r["created_at"]),
                similarity=r.get("similarity"),
                service_name=r.get("metadata", {}).get("service_name")
                if isinstance(r.get("metadata"), dict)
                else None,
                probable_root_cause=r.get("metadata", {}).get("probable_root_cause")
                if isinstance(r.get("metadata"), dict)
                else None,
                solution=r.get("metadata", {}).get("solution")
                if isinstance(r.get("metadata"), dict)
                else None,
            )
            for r in raw_results
        ]

    # Standard database query
    stmt = (
        select(EngineeringKnowledge)
        .where(
            EngineeringKnowledge.org_id == current_org.id,
            EngineeringKnowledge.project_id == current_project.id,
        )
        .options(
            selectinload(EngineeringKnowledge.service),
            selectinload(EngineeringKnowledge.incident),
        )
        .order_by(EngineeringKnowledge.created_at.desc())
        .limit(limit)
    )
    if category:
        stmt = stmt.where(EngineeringKnowledge.category == category)

    res = await db.execute(stmt)
    records = res.scalars().all()

    items: list[KnowledgeItemResponse] = []
    for k in records:
        meta = k.metadata_ or {}
        code = meta.get("incident_code")
        if not code and k.incident_id:
            code = f"INC-{str(k.incident_id)[:6].upper()}"

        svc_name = meta.get("service_name")
        if not svc_name and k.service:
            svc_name = k.service.name

        cause = meta.get("probable_root_cause")
        sol = meta.get("solution")
        stat = meta.get("status")

        items.append(
            KnowledgeItemResponse(
                id=k.id,
                org_id=k.org_id,
                project_id=k.project_id,
                service_id=k.service_id,
                incident_id=k.incident_id,
                incident_code=code,
                title=k.title,
                summary=k.summary,
                category=k.category,
                verification_status=k.verification_status,
                verified_by_user_id=k.verified_by_user_id,
                created_at=k.created_at,
                service_name=svc_name,
                probable_root_cause=cause,
                solution=sol,
                status=stat,
            )
        )

    return items


@router.post(
    "",
    response_model=KnowledgeItemResponse,
    summary="Create a new engineering memory record",
)
async def create_knowledge(
    payload: KnowledgeCreateRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Manually document a verified pattern or runbook entry."""
    svc = KnowledgeService()
    if payload.project_id and payload.project_id != current_project.id:
        raise HTTPException(status_code=400, detail="Project does not match active project")
    if payload.service_id:
        svc_id = await db.scalar(
            select(Service.id).where(
                Service.id == payload.service_id,
                Service.org_id == current_org.id,
                Service.project_id == current_project.id,
            )
        )
        if not svc_id:
            raise HTTPException(status_code=404, detail="Service not found in active project")
    item = await svc.create_knowledge(
        db=db,
        org_id=current_org.id,
        project_id=current_project.id,
        title=payload.title,
        summary=payload.summary,
        category=payload.category,
        verification_status=VerificationStatus.VERIFIED.value,
        service_id=payload.service_id,
        verified_by_user_id=current_user.id,
        metadata=payload.metadata,
    )
    return KnowledgeItemResponse(
        id=item.id,
        org_id=item.org_id,
        project_id=item.project_id,
        service_id=item.service_id,
        incident_id=item.incident_id,
        title=item.title,
        summary=item.summary,
        category=item.category,
        verification_status=item.verification_status,
        verified_by_user_id=item.verified_by_user_id,
        created_at=item.created_at,
    )


@router.post(
    "/promote/{rca_id}",
    response_model=KnowledgeItemResponse,
    summary="Promote a completed RCA to institutional memory",
)
async def promote_rca(
    rca_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Promote an evidence-grounded RCA into institutional memory."""
    stmt = (
        select(IncidentRCA)
        .join(Incident)
        .where(
            IncidentRCA.id == rca_id,
            IncidentRCA.org_id == current_org.id,
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
        )
    )
    res = await db.execute(stmt)
    rca = res.scalars().first()

    if not rca:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="RCA record not found in active organization",
        )

    if (
        rca.status != RCAStatus.COMPLETED.value
        or not rca.supporting_evidence_ids
        or "insufficient evidence" in rca.probable_root_cause.lower()
    ):
        raise HTTPException(
            status_code=409, detail="This analysis has no supported cause to approve"
        )
    evidence_ids = await db.scalars(
        select(Evidence.id).where(
            Evidence.org_id == current_org.id, Evidence.incident_id == rca.incident_id
        )
    )
    if not set(rca.supporting_evidence_ids).issubset({str(e) for e in evidence_ids}):
        raise HTTPException(status_code=409, detail="Citations could not be verified")
    svc = KnowledgeService()
    item = await svc.promote_rca_to_knowledge(
        db=db,
        org_id=current_org.id,
        rca=rca,
        user_id=current_user.id,
    )

    return KnowledgeItemResponse(
        id=item.id,
        org_id=item.org_id,
        service_id=item.service_id,
        incident_id=item.incident_id,
        title=item.title,
        summary=item.summary,
        category=item.category,
        verification_status=item.verification_status,
        verified_by_user_id=item.verified_by_user_id,
        created_at=item.created_at,
    )


@router.patch(
    "/{knowledge_id}/verify",
    response_model=KnowledgeItemResponse,
    summary="Verify an institutional memory record",
)
async def verify_knowledge_item(
    knowledge_id: uuid.UUID,
    payload: KnowledgeVerifyRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Approve and verify an engineering memory entry."""
    svc = KnowledgeService()
    item = await svc.verify_knowledge(
        db=db,
        org_id=current_org.id,
        knowledge_id=knowledge_id,
        project_id=current_project.id,
        user_id=current_user.id,
        status=payload.status,
    )

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Knowledge record not found in active organization",
        )

    return KnowledgeItemResponse(
        id=item.id,
        org_id=item.org_id,
        service_id=item.service_id,
        incident_id=item.incident_id,
        title=item.title,
        summary=item.summary,
        category=item.category,
        verification_status=item.verification_status,
        verified_by_user_id=item.verified_by_user_id,
        created_at=item.created_at,
    )
