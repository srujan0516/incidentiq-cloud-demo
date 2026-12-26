"""Historical Incident Similarity Retrieval Service."""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.vector_search.service import VectorSearchService, reviewed_knowledge_filters
from app.core.models.incident import Incident, IncidentStatus
from app.core.models.knowledge import EngineeringKnowledge

logger = logging.getLogger(__name__)


class HistoricalIncidentService:
    """Discovers and formats similar past incidents, runbooks, and verified solutions."""

    def __init__(self):
        self.vector_search = VectorSearchService()

    async def find_similar_historical_incidents(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        target_incident: Incident,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Retrieve resolved incidents and engineering knowledge records in the same organization
        that share semantic characteristics with the target incident.

        Strictly enforces tenant isolation and evidence grounding.
        """
        if target_incident.org_id != org_id or not target_incident.project_id:
            return []
        query_text = f"{target_incident.title} {target_incident.description or ''}"
        query_vec = await self.vector_search.embedding_provider.embed_text(query_text)

        candidates: list[dict[str, Any]] = []

        # 1. Fetch resolved incidents for this tenant
        resolved_stmt = (
            select(Incident)
            .where(
                Incident.org_id == org_id,
                Incident.project_id == target_incident.project_id,
                Incident.resolved_at
                < (target_incident.source_started_at or target_incident.created_at),
                Incident.id != target_incident.id,
                Incident.status == IncidentStatus.RESOLVED.value,
            )
            .options(selectinload(Incident.service))
            .order_by(Incident.created_at.desc())
            .limit(20)
        )
        res = await db.execute(resolved_stmt)
        resolved_incidents = res.scalars().all()

        for inc in resolved_incidents:
            inc_text = f"{inc.title} {inc.description or ''}"
            inc_vec = await self.vector_search.embedding_provider.embed_text(inc_text)

            dot_product = sum(a * b for a, b in zip(query_vec, inc_vec, strict=False))
            similarity = max(0.0, min(1.0, dot_product))

            # Service match boost (+0.1 if services match)
            if target_incident.service_id and inc.service_id == target_incident.service_id:
                similarity = min(1.0, similarity + 0.1)

            if similarity >= 0.10:
                # Resolution is an observation, never approval of a model's proposed cause.
                known_cause = "No reviewed cause attached"
                resolution = "Resolved. Check the incident timeline for recorded actions."
                prevention = None
                service_name = inc.service.name if inc.service else "System Service"

                candidates.append(
                    {
                        "incident_id": str(inc.id),
                        "incident_code": f"INC-{str(inc.id)[:8].upper()}",
                        "title": inc.title,
                        "relationship": "Similar Past Resolved Incident",
                        "similarity": round(similarity, 4),
                        "affected_service": service_name,
                        "known_root_cause": known_cause,
                        "resolution": resolution,
                        "prevention": prevention,
                        "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
                        "is_knowledge_base": False,
                        "category": "incident",
                    }
                )

        # 2. Fetch and scan Engineering Knowledge items (runbooks, patterns, promoted solutions)
        kb_stmt = (
            select(EngineeringKnowledge)
            .where(
                *reviewed_knowledge_filters(org_id, target_incident.project_id, target_incident.id),
            )
            .options(
                selectinload(EngineeringKnowledge.service),
                selectinload(EngineeringKnowledge.incident),
            )
            .order_by(EngineeringKnowledge.created_at.desc())
            .limit(30)
        )
        kb_res = await db.execute(kb_stmt)
        kb_items = kb_res.scalars().all()

        for item in kb_items:
            # Check if embedding already exists or compute on the fly
            if item.embedding is not None:
                item_vec = list(item.embedding)
            else:
                item_text = f"{item.title} {item.summary}"
                item_vec = await self.vector_search.embedding_provider.embed_text(item_text)

            dot_product = sum(a * b for a, b in zip(query_vec, item_vec, strict=False))
            similarity = max(0.0, min(1.0, dot_product))

            if target_incident.service_id and item.service_id == target_incident.service_id:
                similarity = min(1.0, similarity + 0.12)

            if similarity >= 0.10:
                meta = item.metadata_ or {}
                svc_name = item.service.name if item.service else "Architecture / Platform"
                cause = meta.get("probable_root_cause") or item.title
                sol = meta.get("solution") or item.summary
                prev = meta.get("prevention") or "Follow verified operational runbook procedures."

                inc_id = str(item.incident_id) if item.incident_id else None
                inc_code = (
                    f"INC-{inc_id[:8].upper()}" if inc_id else f"KB-{str(item.id)[:8].upper()}"
                )

                candidates.append(
                    {
                        "id": str(item.id),
                        "incident_id": inc_id or str(item.id),
                        "incident_code": inc_code,
                        "title": item.title,
                        "relationship": f"Institutional Memory ({item.category.capitalize()})",
                        "similarity": round(similarity, 4),
                        "affected_service": svc_name,
                        "known_root_cause": cause,
                        "resolution": sol,
                        "prevention": prev,
                        "resolved_at": item.created_at.isoformat(),
                        "is_knowledge_base": True,
                        "category": item.category,
                        "verification_status": item.verification_status,
                    }
                )

        # Sort combined candidates by similarity descending
        candidates.sort(key=lambda x: x["similarity"], reverse=True)
        return candidates[:limit]
