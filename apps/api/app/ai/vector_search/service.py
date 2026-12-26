"""pgvector Semantic Search Service with Strict Multi-Tenancy."""

import logging
import math
import uuid
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings.factory import get_embedding_provider
from app.core.models.evidence import Evidence
from app.core.models.incident import Incident
from app.core.models.knowledge import EngineeringKnowledge, VerificationStatus

logger = logging.getLogger(__name__)


def _py_cosine_similarity(vec1: list[float], vec2: list[float]) -> float:
    """Calculate cosine similarity in Python for SQLite test environments."""
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot = sum(a * b for a, b in zip(vec1, vec2, strict=False))
    norm1 = math.sqrt(sum(a * a for a in vec1))
    norm2 = math.sqrt(sum(b * b for b in vec2))
    if norm1 > 1e-9 and norm2 > 1e-9:
        return dot / (norm1 * norm2)
    return 0.0


def reviewed_knowledge_filters(
    org_id: uuid.UUID, project_id: uuid.UUID, exclude_incident_id: uuid.UUID | None = None
):
    """Legacy auto-confirmed entries lack a separate review and cannot seed investigations."""
    filters = [
        EngineeringKnowledge.org_id == org_id,
        EngineeringKnowledge.project_id == project_id,
        EngineeringKnowledge.verification_status == VerificationStatus.VERIFIED.value,
        EngineeringKnowledge.verified_by_user_id.is_not(None),
    ]
    if exclude_incident_id:
        filters.append(
            EngineeringKnowledge.incident_id.is_(None)
            | (EngineeringKnowledge.incident_id != exclude_incident_id)
        )
    return filters


class VectorSearchService:
    """Performs semantic similarity searches over evidence and knowledge records using pgvector.

    Features native pgvector execution on PostgreSQL and seamless fallback to in-memory cosine
    similarity on SQLite test fixtures.
    """

    def __init__(self):
        self.embedding_provider = get_embedding_provider()

    async def search_evidence(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        query_text: str,
        project_id: uuid.UUID,
        service_id: uuid.UUID | None = None,
        evidence_type: str | None = None,
        exclude_incident_id: uuid.UUID | None = None,
        limit: int = 10,
        min_similarity: float = 0.25,
    ) -> list[dict[str, Any]]:
        """Search evidence items by cosine similarity.

        Guarantees strict tenant isolation by always filtering by org_id.
        """
        query_embedding = await self.embedding_provider.embed_text(query_text)

        scoped_incident = Evidence.incident.has(
            and_(Incident.org_id == org_id, Incident.project_id == project_id)
        )
        # Check if database backend is SQLite or PostgreSQL
        bind = db.get_bind()
        is_sqlite = (bind.dialect.name == "sqlite") if bind else False

        if is_sqlite:
            # In-memory cosine similarity for SQLite tests
            stmt = select(Evidence).where(
                and_(
                    Evidence.org_id == org_id,
                    scoped_incident,
                    Evidence.embedding.is_not(None),
                )
            )
            if service_id:
                stmt = stmt.where(Evidence.service_id == service_id)
            if evidence_type:
                stmt = stmt.where(Evidence.evidence_type == evidence_type)
            if exclude_incident_id:
                stmt = stmt.where(Evidence.incident_id != exclude_incident_id)

            res = await db.execute(stmt)
            evidences = res.scalars().all()

            scored = []
            for ev in evidences:
                emb = list(ev.embedding) if ev.embedding is not None else []
                sim = _py_cosine_similarity(query_embedding, emb)
                if sim >= min_similarity:
                    scored.append((ev, sim))

            scored.sort(key=lambda x: x[1], reverse=True)
            results = []
            for ev, sim in scored[:limit]:
                results.append(
                    {
                        "id": str(ev.id),
                        "evidence_type": ev.evidence_type,
                        "source": ev.source,
                        "title": ev.title,
                        "content": ev.content,
                        "similarity": round(sim, 4),
                        "reliability_score": ev.reliability_score,
                        "timestamp": ev.timestamp.isoformat(),
                        "incident_id": str(ev.incident_id) if ev.incident_id else None,
                        "service_id": str(ev.service_id) if ev.service_id else None,
                    }
                )
            return results

        # Native pgvector cosine search on PostgreSQL
        distance_expr = Evidence.embedding.cosine_distance(query_embedding)
        stmt = (
            select(Evidence, distance_expr.label("distance"))
            .where(
                and_(
                    Evidence.org_id == org_id,
                    scoped_incident,
                    Evidence.embedding.is_not(None),
                )
            )
            .order_by(distance_expr.asc())
            .limit(limit)
        )

        if service_id:
            stmt = stmt.where(Evidence.service_id == service_id)
        if evidence_type:
            stmt = stmt.where(Evidence.evidence_type == evidence_type)
        if exclude_incident_id:
            stmt = stmt.where(Evidence.incident_id != exclude_incident_id)

        res = await db.execute(stmt)
        results = []

        for evidence, distance in res.all():
            similarity = max(0.0, 1.0 - (distance if distance is not None else 1.0))
            if similarity >= min_similarity:
                results.append(
                    {
                        "id": str(evidence.id),
                        "evidence_type": evidence.evidence_type,
                        "source": evidence.source,
                        "title": evidence.title,
                        "content": evidence.content,
                        "similarity": round(similarity, 4),
                        "reliability_score": evidence.reliability_score,
                        "timestamp": evidence.timestamp.isoformat(),
                        "incident_id": str(evidence.incident_id) if evidence.incident_id else None,
                        "service_id": str(evidence.service_id) if evidence.service_id else None,
                    }
                )

        return results

    async def search_knowledge(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        query_text: str,
        project_id: uuid.UUID,
        category: str | None = None,
        exclude_incident_id: uuid.UUID | None = None,
        limit: int = 5,
        min_similarity: float = 0.30,
    ) -> list[dict[str, Any]]:
        """Search engineering memory items by semantic similarity.

        Guarantees strict tenant isolation by always filtering by org_id.
        """
        query_embedding = await self.embedding_provider.embed_text(query_text)

        bind = db.get_bind()
        is_sqlite = (bind.dialect.name == "sqlite") if bind else False

        knowledge_filters = reviewed_knowledge_filters(org_id, project_id, exclude_incident_id)
        if is_sqlite:
            stmt = select(EngineeringKnowledge).where(
                and_(
                    *knowledge_filters,
                    EngineeringKnowledge.embedding.is_not(None),
                )
            )
            if category:
                stmt = stmt.where(EngineeringKnowledge.category == category)

            res = await db.execute(stmt)
            items = res.scalars().all()

            scored = []
            for item in items:
                emb = list(item.embedding) if item.embedding is not None else []
                sim = _py_cosine_similarity(query_embedding, emb)
                if sim >= min_similarity:
                    scored.append((item, sim))

            scored.sort(key=lambda x: x[1], reverse=True)
            results = []
            for item, sim in scored[:limit]:
                results.append(
                    {
                        "id": str(item.id),
                        "title": item.title,
                        "summary": item.summary,
                        "category": item.category,
                        "verification_status": item.verification_status,
                        "similarity": round(sim, 4),
                        "created_at": item.created_at.isoformat(),
                    }
                )
            return results

        # Native PostgreSQL pgvector
        distance_expr = EngineeringKnowledge.embedding.cosine_distance(query_embedding)
        stmt = (
            select(EngineeringKnowledge, distance_expr.label("distance"))
            .where(
                and_(
                    *knowledge_filters,
                    EngineeringKnowledge.embedding.is_not(None),
                )
            )
            .order_by(distance_expr.asc())
            .limit(limit)
        )

        if category:
            stmt = stmt.where(EngineeringKnowledge.category == category)

        res = await db.execute(stmt)
        results = []

        for item, distance in res.all():
            similarity = max(0.0, 1.0 - (distance if distance is not None else 1.0))
            if similarity >= min_similarity:
                results.append(
                    {
                        "id": str(item.id),
                        "title": item.title,
                        "summary": item.summary,
                        "category": item.category,
                        "verification_status": item.verification_status,
                        "similarity": round(similarity, 4),
                        "created_at": item.created_at.isoformat(),
                    }
                )

        return results
