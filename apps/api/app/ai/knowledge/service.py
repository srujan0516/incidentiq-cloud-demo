"""Engineering Memory and Institutional Knowledge Service."""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.embeddings.factory import get_embedding_provider
from app.core.models.knowledge import EngineeringKnowledge, KnowledgeCategory, VerificationStatus
from app.core.models.rca import IncidentRCA, RCAStatus

logger = logging.getLogger(__name__)


class KnowledgeService:
    """Manages institutional engineering memory with verification workflows and vector search."""

    def __init__(self):
        self.embedding_provider = get_embedding_provider()

    async def create_knowledge(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        title: str,
        summary: str,
        category: str = KnowledgeCategory.PATTERN.value,
        verification_status: str = VerificationStatus.SYSTEM_GENERATED.value,
        service_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        verified_by_user_id: uuid.UUID | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> EngineeringKnowledge:
        """Create an engineering memory item and generate its embedding vector."""
        text_for_embedding = f"{title}\nCategory: {category}\n{summary}"
        try:
            embedding = await self.embedding_provider.embed_text(text_for_embedding)
        except RuntimeError:
            logger.warning("Embedding unavailable. Storing knowledge without a vector.")
            embedding = None

        item = EngineeringKnowledge(
            org_id=org_id,
            project_id=project_id,
            service_id=service_id,
            incident_id=incident_id,
            title=title,
            summary=summary,
            category=category,
            verification_status=verification_status,
            verified_by_user_id=verified_by_user_id,
            embedding=embedding,
            metadata_=metadata or {},
        )
        db.add(item)
        await db.commit()
        await db.refresh(item)
        return item

    async def promote_rca_to_knowledge(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        rca: IncidentRCA,
        user_id: uuid.UUID | None = None,
    ) -> EngineeringKnowledge:
        """Promote a completed RCA into institutional memory."""
        if rca.org_id != org_id or rca.status != RCAStatus.COMPLETED.value:
            raise ValueError("Only a completed analysis in this organization may be promoted.")
        title = f"Root Cause Diagnosis: {rca.probable_root_cause[:80]}"
        remediation_text = "; ".join(rca.immediate_remediation or [])
        prevention_text = "; ".join(rca.long_term_prevention or [])

        summary = (
            f"Probable Cause: {rca.probable_root_cause}\n"
            f"Remediation: {remediation_text}\n"
            f"Prevention: {prevention_text}"
        )

        status = (
            VerificationStatus.VERIFIED.value
            if user_id
            else VerificationStatus.SYSTEM_GENERATED.value
        )

        project_id = None
        service_id = None
        service_name = None
        if rca.incident_id:
            from app.core.models.incident import Incident

            inc_stmt = (
                select(Incident)
                .where(Incident.id == rca.incident_id, Incident.org_id == org_id)
                .options(selectinload(Incident.service))
            )
            res = await db.execute(inc_stmt)
            inc_obj = res.scalars().first()
            if inc_obj:
                project_id = inc_obj.project_id
                service_id = inc_obj.service_id
                if inc_obj.service:
                    service_name = inc_obj.service.name

        if not project_id:
            raise ValueError("RCA must belong to an incident in a project.")
        return await self.create_knowledge(
            db=db,
            org_id=org_id,
            project_id=project_id,
            service_id=service_id,
            title=title,
            summary=summary,
            category=KnowledgeCategory.ROOT_CAUSE.value,
            verification_status=status,
            incident_id=rca.incident_id,
            verified_by_user_id=user_id,
            metadata={
                "rca_id": str(rca.id),
                "incident_code": f"INC-{str(rca.incident_id)[:6].upper()}"
                if rca.incident_id
                else None,
                "confidence_score": rca.confidence_score,
                "affected_services": rca.affected_services
                or ([service_name] if service_name else []),
                "probable_root_cause": rca.probable_root_cause,
                "solution": remediation_text,
            },
        )

    async def verify_knowledge(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        knowledge_id: uuid.UUID,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        status: str = VerificationStatus.VERIFIED.value,
    ) -> EngineeringKnowledge | None:
        """Human confirmation/verification workflow for engineering knowledge."""
        stmt = select(EngineeringKnowledge).where(
            EngineeringKnowledge.id == knowledge_id,
            EngineeringKnowledge.project_id == project_id,
            EngineeringKnowledge.org_id == org_id,
        )
        res = await db.execute(stmt)
        item = res.scalars().first()
        if not item:
            return None

        item.verification_status = status
        item.verified_by_user_id = user_id
        await db.commit()
        await db.refresh(item)
        return item
