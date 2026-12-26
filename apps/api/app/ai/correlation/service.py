"""Change-Incident Correlation Service.

Discovers temporal and architectural links between production incidents,
recent deployments, and pull request change risk analyses while strictly
preserving the critical distinction: correlation is not causation.
"""

import logging
from datetime import UTC, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.models.deployment import Deployment, DeploymentEnvironment, DeploymentStatus
from app.core.models.incident import Incident
from app.core.models.project import Repository, Service
from app.core.models.pull_request import AnalysisStatus, PRAnalysis, PullRequest

logger = logging.getLogger(__name__)


async def recent_deployments(db: AsyncSession, incident: Incident, lookback_hours: int):
    """Only successful production changes to this service before the first signal are candidates."""
    if not incident.service_id or not incident.project_id:
        return []
    onset = incident.source_started_at or incident.created_at
    query = (
        select(Deployment)
        .join(Service)
        .where(
            Deployment.org_id == incident.org_id,
            Service.org_id == incident.org_id,
            Service.project_id == incident.project_id,
            Deployment.service_id == incident.service_id,
            Deployment.environment == DeploymentEnvironment.PRODUCTION.value,
            Deployment.status == DeploymentStatus.SUCCESS.value,
            Deployment.deployment_time.between(onset - timedelta(hours=lookback_hours), onset),
            Deployment.repository_id.is_(None)
            | Deployment.repository.has(
                (Repository.org_id == incident.org_id)
                & (Repository.project_id == incident.project_id)
            ),
        )
        .options(selectinload(Deployment.service))
        .order_by(Deployment.deployment_time.desc())
    )
    return (await db.scalars(query)).all()


async def deployment_change(db: AsyncSession, dep: Deployment):
    if not dep.repository_id:
        return None, None
    # A SHA can occur in a fork or on more than one PR. Avoid guessing when ambiguous.
    matches = await db.scalars(
        select(PullRequest)
        .where(
            PullRequest.org_id == dep.org_id,
            PullRequest.repository_id == dep.repository_id,
            PullRequest.head_sha == dep.commit_sha,
        )
        .limit(2)
    )
    prs = matches.all()
    if len(prs) != 1:
        return None, None
    pr = prs[0]
    analysis = await db.scalar(
        select(PRAnalysis)
        .where(
            PRAnalysis.org_id == dep.org_id,
            PRAnalysis.pull_request_id == pr.id,
            PRAnalysis.commit_sha == dep.commit_sha,
            PRAnalysis.status == AnalysisStatus.COMPLETED.value,
        )
        .order_by(PRAnalysis.created_at.desc())
        .limit(1)
    )
    return pr, analysis


class CorrelationService:
    """Correlates incidents with recent deployments and PR change risk analyses."""

    @staticmethod
    async def find_correlated_changes(
        db: AsyncSession,
        incident: Incident,
        lookback_hours: int = 4,
    ) -> list[dict[str, Any]]:
        """Identify deployments and pull requests temporally proximate to the incident.

        Strictly flags relationships as correlation without asserting false causation.
        """
        deployments = await recent_deployments(db, incident, lookback_hours)
        onset = incident.source_started_at or incident.created_at

        correlations: list[dict[str, Any]] = []

        for dep in deployments:
            inc_dt = onset if onset.tzinfo else onset.replace(tzinfo=UTC)
            dep_dt = (
                dep.deployment_time
                if dep.deployment_time.tzinfo
                else dep.deployment_time.replace(tzinfo=UTC)
            )
            time_diff_seconds = (inc_dt - dep_dt).total_seconds()
            time_diff_minutes = round(time_diff_seconds / 60, 1)

            pr, latest_analysis = await deployment_change(db, dep)

            pr_info = None
            risk_info = None
            if pr:
                pr_info = {
                    "pr_number": pr.pr_number,
                    "title": pr.title,
                    "author": pr.author,
                    "head_branch": pr.head_branch,
                    "base_branch": pr.base_branch,
                    "html_url": pr.html_url,
                }
                if latest_analysis:
                    risk_info = {
                        "risk_level": latest_analysis.risk_level,
                        "risk_score": latest_analysis.risk_score,
                        "summary": latest_analysis.summary,
                        "blast_radius": latest_analysis.blast_radius,
                    }

            service_name = dep.service.name if dep.service else "unknown"

            correlations.append(
                {
                    "deployment_id": str(dep.id),
                    "service_name": service_name,
                    "environment": dep.environment,
                    "commit_sha": dep.commit_sha,
                    "branch": dep.branch,
                    "deployed_by": dep.deployed_by,
                    "deployment_time": dep.deployment_time.isoformat(),
                    "proximity_minutes": time_diff_minutes,
                    "temporal_summary": (
                        f"Deployment executed {abs(time_diff_minutes)} min "
                        f"{'prior to' if time_diff_minutes >= 0 else 'after'} incident onset"
                    ),
                    "relationship_type": "correlated_deployment",
                    "causation_established": False,  # Explicitly preserve correlation != causation
                    "pull_request": pr_info,
                    "change_risk": risk_info,
                }
            )

        return correlations
