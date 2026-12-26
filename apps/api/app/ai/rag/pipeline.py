"""Focused Evidence-Grounded RAG Pipeline for Root Cause Analysis."""

import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.evidence.collector import EvidenceCollector
from app.ai.llm.factory import get_llm_provider
from app.ai.rag.context_builder import RAGContextBuilder
from app.ai.rca.confidence import DeterministicConfidenceEngine
from app.ai.rca.schema import StructuredRCAResponse
from app.ai.vector_search.service import VectorSearchService
from app.core.models.incident import Incident, IncidentEvent, IncidentEventType
from app.core.models.rca import IncidentRCA, RCAStatus
from app.domains.incidents.historical import HistoricalIncidentService

logger = logging.getLogger(__name__)


def _validate_citations(result: StructuredRCAResponse, tags: dict[str, str]) -> None:
    """Resolve each reference only against evidence actually supplied to this model run."""

    def resolve(references: list[str]) -> list[str]:
        resolved = []
        for reference in references:
            key = reference.strip().strip("[]")
            if key in tags:
                resolved.append(tags[key])
            elif key in tags.values():
                resolved.append(key)
            else:
                raise ValueError("Unrecognized evidence reference")
        return list(dict.fromkeys(resolved))

    result.supporting_evidence_ids = resolve(result.supporting_evidence_ids)
    result.contradicting_evidence_ids = resolve(result.contradicting_evidence_ids)
    abstained = "insufficient evidence" in result.probable_root_cause.lower()
    if not abstained and not result.supporting_evidence_ids:
        raise ValueError("Missing citation for probable cause")
    for candidate in result.root_cause_candidates:
        candidate.supporting_evidence = resolve(candidate.supporting_evidence)
        candidate.contradicting_evidence = resolve(candidate.contradicting_evidence)
        if not abstained and not candidate.supporting_evidence:
            raise ValueError("Missing citation for hypothesis")


class RAGInvestigationPipeline:
    """Orchestrates evidence collection, semantic retrieval, and structured RCA generation."""

    def __init__(self):
        self.llm = get_llm_provider()
        self.evidence_collector = EvidenceCollector()
        self.historical_service = HistoricalIncidentService()
        self.vector_search = VectorSearchService()

    async def investigate_incident(
        self,
        db: AsyncSession,
        incident: Incident,
    ) -> IncidentRCA:
        """Execute end-to-end evidence-grounded investigation pipeline."""
        logger.info(f"Starting RAG investigation for Incident {incident.id} ('{incident.title}')")

        # 1. Collect all normalized evidence (telemetry, deployments, PRs)
        evidences = await self.evidence_collector.collect_for_incident(db, incident)

        # Keep provider failures out of incident state and the human-reviewed knowledge base.
        try:
            historical = await self.historical_service.find_similar_historical_incidents(
                db=db,
                org_id=incident.org_id,
                target_incident=incident,
                limit=3,
            )
            knowledge_items = await self.vector_search.search_knowledge(
                db=db,
                org_id=incident.org_id,
                project_id=incident.project_id,
                exclude_incident_id=incident.id,
                query_text=f"{incident.title} {incident.description or ''}",
                limit=3,
            )
            prompt, tag_to_id = RAGContextBuilder.build_prompt(
                incident=incident,
                evidences=evidences,
                historical_incidents=historical,
                knowledge_items=knowledge_items,
            )
            result = await self.llm.generate_structured(prompt=prompt, schema=StructuredRCAResponse)
            _validate_citations(result, tag_to_id)
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.warning("RCA unavailable for incident %s (%s)", incident.id, type(exc).__name__)
            record = IncidentRCA(
                org_id=incident.org_id,
                incident_id=incident.id,
                status=RCAStatus.DEGRADED.value,
                summary="AI analysis unavailable. Review the collected evidence manually.",
                impact="Impact has not been assessed.",
                timeline_interpretation="See the incident timeline for recorded events.",
                root_cause_candidates=[],
                probable_root_cause="Insufficient evidence.",
                supporting_evidence_ids=[],
                contradicting_evidence_ids=[],
                affected_services=[],
                confidence_score=0.0,
                confidence_factors={"score": 0.0, "rating": "LOW", "factors": []},
                uncertainty_notes="Retrieval, generation or evidence validation failed.",
                immediate_remediation=[],
                long_term_prevention=[],
                validation_steps=[],
            )
            db.add(record)
            await db.commit()
            await db.refresh(record)
            return record

        cited = [item for item in evidences if str(item.id) in result.supporting_evidence_ids]
        confidence_score, confidence_factors = DeterministicConfidenceEngine.calculate(
            evidences=cited,
            probable_root_cause=result.probable_root_cause,
            contradicting_evidence_count=len(result.contradicting_evidence_ids),
            has_similar_historical_precedent=any(item["is_knowledge_base"] for item in historical),
        )
        related_deploy_id = next(
            (e.deployment_id for e in cited if e.evidence_type == "deployment"), None
        )
        # Append revisions. A retry must never rewrite the analysis reviewed by an engineer.
        record = IncidentRCA(
            org_id=incident.org_id,
            incident_id=incident.id,
            status=RCAStatus.COMPLETED.value,
            summary=result.incident_summary,
            impact=result.impact,
            timeline_interpretation=result.timeline_interpretation,
            root_cause_candidates=[c.model_dump() for c in result.root_cause_candidates],
            probable_root_cause=result.probable_root_cause,
            supporting_evidence_ids=result.supporting_evidence_ids,
            contradicting_evidence_ids=result.contradicting_evidence_ids,
            affected_services=result.affected_services,
            related_deployment_id=related_deploy_id,
            confidence_score=confidence_score,
            confidence_factors=confidence_factors,
            uncertainty_notes=result.uncertainty_notes,
            immediate_remediation=result.immediate_remediation,
            long_term_prevention=result.long_term_prevention,
            validation_steps=result.validation_steps,
            raw_llm_response=result.model_dump(),
        )
        db.add(record)
        await db.flush()
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type=IncidentEventType.TIMELINE.value,
                source="incidentiq_ai",
                title="AI investigation draft available",
                description="Review the evidence before confirming a cause.",
                payload={"rca_id": str(record.id), "confidence": confidence_score},
            )
        )
        await db.commit()
        await db.refresh(record)
        return record
