"""Evidence Collector Service.

Aggregates, correlates, and normalizes evidence items across telemetry,
recent deployments, pull requests, and incident timeline events.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.correlation.service import deployment_change, recent_deployments
from app.ai.evidence.normalizer import EvidenceNormalizer
from app.core.models.evidence import Evidence
from app.core.models.incident import Incident

logger = logging.getLogger(__name__)


class EvidenceCollector:
    """Collects and correlates all relevant evidence for a given incident."""

    @staticmethod
    async def collect_for_incident(
        db: AsyncSession,
        incident: Incident,
        lookback_hours: int = 4,
    ) -> list[Evidence]:
        """Gather all existing and correlated evidence for an incident.

        1. Fetches directly attached evidence records.
        2. Discovers recent deployments for the incident's service within lookback window.
        3. Normalizes and persists any newly correlated deployment/PR evidence.
        4. Returns all unified evidence records.
        """
        # 1. Fetch already attached evidence
        existing_stmt = (
            select(Evidence)
            .where(Evidence.incident_id == incident.id, Evidence.org_id == incident.org_id)
            .order_by(Evidence.timestamp.asc())
        )
        res = await db.execute(existing_stmt)
        collected_evidence: list[Evidence] = list(res.scalars().all())

        deployments = await recent_deployments(db, incident, lookback_hours)
        eligible = {dep.id for dep in deployments}
        collected_evidence = [
            e
            for e in collected_evidence
            if (e.deployment_id in eligible if e.deployment_id else e.source != "github_pr")
        ]
        existing_deploy_ids = {e.deployment_id for e in collected_evidence if e.deployment_id}

        for dep in deployments:
            if dep.id in existing_deploy_ids:
                continue
            service_name = dep.service.name
            pr, analysis = await deployment_change(db, dep)

            pr_number = pr.pr_number if pr else None
            pr_title = pr.title if pr else None

            # Create normalized deployment evidence
            norm_dep = EvidenceNormalizer.from_deployment(
                service_name=service_name,
                commit_sha=dep.commit_sha,
                branch=dep.branch,
                environment=dep.environment,
                deployed_by=dep.deployed_by,
                timestamp=dep.deployment_time,
                pr_number=pr_number,
                pr_title=pr_title,
            )

            dep_evidence = Evidence(
                org_id=incident.org_id,
                incident_id=incident.id,
                deployment_id=dep.id,
                service_id=incident.service_id,
                evidence_type=norm_dep.evidence_type,
                source=norm_dep.source,
                title=norm_dep.title,
                content=norm_dep.content,
                structured_data=norm_dep.structured_data,
                reliability_score=norm_dep.reliability_score,
                timestamp=norm_dep.timestamp,
            )
            db.add(dep_evidence)
            collected_evidence.append(dep_evidence)
            existing_deploy_ids.add(dep.id)

            # If PR has analysis, add code change risk evidence
            if pr and analysis:
                code_evidence = Evidence(
                    org_id=incident.org_id,
                    incident_id=incident.id,
                    service_id=incident.service_id,
                    deployment_id=dep.id,
                    evidence_type="code_change",
                    source="github_pr",
                    title=f"PR #{pr.pr_number} Risk Analysis: {analysis.risk_level.upper()} ({analysis.risk_score}/100)",
                    content=(
                        f"Pull Request #{pr.pr_number} '{pr.title}' by {pr.author} matched the deployed commit.\n"
                        f"Evaluated Risk: {analysis.risk_level.upper()} ({analysis.risk_score}/100).\n"
                        f"Summary: {analysis.summary}\n"
                        f"Blast Radius: {analysis.blast_radius.get('impact_level', 'isolated') if analysis.blast_radius else 'isolated'}."
                    ),
                    structured_data={
                        "pr_number": pr.pr_number,
                        "risk_score": analysis.risk_score,
                        "risk_level": analysis.risk_level,
                        "blast_radius": analysis.blast_radius,
                    },
                    reliability_score=0.95,
                    timestamp=pr.merged_at or dep.deployment_time,
                )
                db.add(code_evidence)
                collected_evidence.append(code_evidence)

        await db.commit()
        for ev in collected_evidence:
            await db.refresh(ev)

        return collected_evidence
