"""Automatic PR Analysis Pipeline."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.risk.blast_radius import BlastRadiusAnalyzer
from app.ai.risk.engine import DeterministicRiskEngine
from app.core.models.incident import Incident, IncidentSeverity
from app.core.models.project import Repository, Service
from app.core.models.pull_request import AnalysisStatus, PRAnalysis, PullRequest
from app.integrations.github.feedback import GitHubFeedbackService

logger = logging.getLogger(__name__)

# Instantiate global engines
_risk_engine = DeterministicRiskEngine()
_blast_analyzer = BlastRadiusAnalyzer()


def evaluate_deterministic_risk(
    files_changed: list[dict[str, Any]],
    has_previous_incidents: bool = False,
    service_name: str | None = None,
) -> tuple[str, int, str, list[dict[str, Any]]]:
    """Compatibility wrapper around DeterministicRiskEngine."""
    return _risk_engine.evaluate(
        files_changed=files_changed,
        has_previous_incidents=has_previous_incidents,
        service_name=service_name,
    )


async def run_pr_analysis_pipeline(
    db: AsyncSession,
    org_id: uuid.UUID,
    repository: Repository,
    pull_request: PullRequest,
    raw_payload: dict[str, Any],
) -> PRAnalysis:
    """Execute end-to-end PR change intelligence analysis pipeline."""
    commit_sha = pull_request.head_sha or "0000000"

    # Idempotency check: Don't duplicate analysis for the same commit
    existing_stmt = select(PRAnalysis).where(
        PRAnalysis.pull_request_id == pull_request.id,
        PRAnalysis.commit_sha == commit_sha,
    )
    res = await db.execute(existing_stmt)
    existing_analysis = res.scalars().first()

    if existing_analysis:
        logger.info(
            f"Analysis already exists for PR #{pull_request.pr_number} commit {commit_sha[:8]}"
        )
        return existing_analysis

    # Extract changed files from payload if present
    files = raw_payload.get("pull_request", {}).get("files", [])
    # Standard PR deliveries may lack files. Missing evidence is not a low-risk result.
    expected = raw_payload.get("pull_request", {}).get("changed_files")
    if (
        not isinstance(files, list)
        or not files
        or (expected is not None and len(files) != expected)
    ):
        analysis = PRAnalysis(
            org_id=org_id,
            pull_request_id=pull_request.id,
            commit_sha=commit_sha,
            status=AnalysisStatus.FAILED.value,
            risk_level="unknown",
            risk_score=0,
            summary="Changed files unavailable or incomplete. Risk has not been assessed.",
            feedback_status="skipped",
            details={"files_evaluated_count": 0},
        )
        db.add(analysis)
        await db.flush()
        return analysis

    recent_incidents_stmt = (
        select(Incident.id)
        .join(Service)
        .where(
            Incident.org_id == org_id,
            Incident.project_id == repository.project_id,
            Service.org_id == org_id,
            Service.project_id == repository.project_id,
            Service.slug == repository.name,
            Incident.created_at >= datetime.now(UTC) - timedelta(days=30),
            Incident.severity.in_([IncidentSeverity.P1.value, IncidentSeverity.P2.value]),
        )
        .limit(1)
    )
    has_incidents = await db.scalar(recent_incidents_stmt) is not None

    # 1. Deterministic risk calculation
    risk_level, risk_score, summary, rules = _risk_engine.evaluate(
        files_changed=files,
        has_previous_incidents=has_incidents,
        service_name=repository.name,
    )

    # 2. Blast radius calculation
    blast_radius = _blast_analyzer.analyze(
        files_changed=files,
        repository_name=repository.full_name,
        service_name=repository.name,
    )

    analysis = PRAnalysis(
        org_id=org_id,
        pull_request_id=pull_request.id,
        commit_sha=commit_sha,
        status=AnalysisStatus.COMPLETED.value,
        risk_level=risk_level,
        risk_score=risk_score,
        summary=summary,
        risk_factors=rules,
        blast_radius=blast_radius,
        details={
            "rules_triggered": rules,
            "files_evaluated_count": len(files),
            "files": files,
            "head_branch": pull_request.head_branch,
            "base_branch": pull_request.base_branch,
            "blast_radius": blast_radius,
        },
        feedback_status="queued",
        completed_at=datetime.now(UTC),
    )
    db.add(analysis)
    await db.flush()

    # 3. Deliver GitHub feedback
    feedback_svc = GitHubFeedbackService()
    installation_id = raw_payload.get("installation", {}).get("id")
    await feedback_svc.publish_check_run(
        installation_id=installation_id,
        repo_full_name=repository.full_name,
        pr=pull_request,
        analysis=analysis,
    )
    await db.flush()

    # 4. Dispatch notification if high-risk change detected
    if risk_score >= 60 or risk_level.lower() in ["high", "critical"]:
        from app.integrations.notifications.service import notification_service

        await notification_service.notify_high_risk_pr(
            pr_number=pull_request.pr_number,
            repo_name=repository.full_name,
            title=pull_request.title,
            risk_score=risk_score,
            risk_level=risk_level,
            risk_factors=rules,
            project_id=repository.project_id,
            db=db,
        )

    return analysis
