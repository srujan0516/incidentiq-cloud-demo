"""Code Changes and PR Analysis Router."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import (
    get_current_org,
    require_current_project,
    require_role,
)
from app.core.db.session import get_db
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project, Repository
from app.core.models.pull_request import PullRequest

router = APIRouter()


class PRAnalysisSummary(BaseModel):
    id: uuid.UUID
    commit_sha: str
    status: str
    risk_level: str
    risk_score: int
    summary: str
    risk_factors: list[dict[str, Any]] | None = None
    blast_radius: dict[str, Any] | None = None
    completed_at: datetime | None


class PullRequestItemResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    repository_id: uuid.UUID
    pr_number: int
    title: str
    author: str
    state: str
    head_branch: str
    base_branch: str
    head_sha: str
    html_url: str | None
    created_at: datetime
    latest_analysis: PRAnalysisSummary | None


class PullRequestDetailResponse(PullRequestItemResponse):
    analyses: list[PRAnalysisSummary]
    details: dict[str, Any] | None = None


@router.get(
    "",
    response_model=list[PullRequestItemResponse],
    summary="List pull requests and their change risk analysis results",
)
async def list_pull_requests(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    state_filter: Annotated[str | None, Query(alias="state")] = None,
    limit: Annotated[int, Query(le=100)] = 50,
):
    """Retrieve all synchronized pull requests with their latest risk assessment."""
    query = (
        select(PullRequest)
        .join(PullRequest.repository)
        .where(PullRequest.org_id == current_org.id)
        .options(selectinload(PullRequest.analyses), selectinload(PullRequest.repository))
        .order_by(PullRequest.created_at.desc())
        .limit(limit)
    )
    if current_project:
        query = query.where(Repository.project_id == current_project.id)

    if state_filter:
        query = query.where(PullRequest.state == state_filter.lower())

    res = await db.execute(query)
    prs = res.scalars().all()

    items = []
    for pr in prs:
        latest = None
        if pr.analyses:
            sorted_analyses = sorted(pr.analyses, key=lambda a: a.created_at, reverse=True)
            a = sorted_analyses[0]
            latest = PRAnalysisSummary(
                id=a.id,
                commit_sha=a.commit_sha,
                status=a.status,
                risk_level=a.risk_level,
                risk_score=a.risk_score,
                summary=a.summary,
                risk_factors=a.risk_factors or (a.details or {}).get("rules_triggered"),
                blast_radius=a.blast_radius,
                completed_at=a.completed_at,
            )

        items.append(
            PullRequestItemResponse(
                id=pr.id,
                org_id=pr.org_id,
                repository_id=pr.repository_id,
                pr_number=pr.pr_number,
                title=pr.title,
                author=pr.author,
                state=pr.state,
                head_branch=pr.head_branch,
                base_branch=pr.base_branch,
                head_sha=pr.head_sha,
                html_url=pr.html_url,
                created_at=pr.created_at,
                latest_analysis=latest,
            )
        )

    return items


@router.get(
    "/{pr_id}",
    response_model=PullRequestDetailResponse,
    summary="Get PR details and full analysis history",
)
async def get_pull_request(
    pr_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Retrieve a specific pull request with its full analysis details."""
    stmt = (
        select(PullRequest)
        .where(
            PullRequest.id == pr_id,
            PullRequest.org_id == current_org.id,
            PullRequest.repository.has(Repository.project_id == current_project.id),
        )
        .options(selectinload(PullRequest.analyses))
    )
    res = await db.execute(stmt)
    pr = res.scalars().first()

    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pull request not found in active organization",
        )

    analyses = [
        PRAnalysisSummary(
            id=a.id,
            commit_sha=a.commit_sha,
            status=a.status,
            risk_level=a.risk_level,
            risk_score=a.risk_score,
            summary=a.summary,
            risk_factors=a.risk_factors or (a.details or {}).get("rules_triggered"),
            blast_radius=a.blast_radius,
            completed_at=a.completed_at,
        )
        for a in pr.analyses
    ]

    latest = analyses[-1] if analyses else None
    details = pr.analyses[-1].details if pr.analyses else None

    return PullRequestDetailResponse(
        id=pr.id,
        org_id=pr.org_id,
        repository_id=pr.repository_id,
        pr_number=pr.pr_number,
        title=pr.title,
        author=pr.author,
        state=pr.state,
        head_branch=pr.head_branch,
        base_branch=pr.base_branch,
        head_sha=pr.head_sha,
        html_url=pr.html_url,
        created_at=pr.created_at,
        latest_analysis=latest,
        analyses=analyses,
        details=details,
    )


@router.post(
    "/{pr_id}/analyze",
    response_model=PRAnalysisSummary,
    summary="Trigger or re-execute risk analysis and blast radius computation for a pull request",
)
async def reanalyze_pull_request(
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    pr_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Re-executes deterministic risk calculation and architectural blast radius analysis on a PR."""
    stmt = (
        select(PullRequest)
        .where(
            PullRequest.id == pr_id,
            PullRequest.org_id == current_org.id,
            PullRequest.repository.has(Repository.project_id == current_project.id),
        )
        .options(selectinload(PullRequest.analyses), selectinload(PullRequest.repository))
    )
    res = await db.execute(stmt)
    pr = res.scalars().first()

    if not pr:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pull request not found in active organization",
        )

    from datetime import UTC, datetime

    from app.ai.risk.blast_radius import BlastRadiusAnalyzer
    from app.ai.risk.engine import DeterministicRiskEngine
    from app.core.models.incident import Incident, IncidentSeverity
    from app.core.models.pull_request import AnalysisStatus, PRAnalysis

    # Check recent P1/P2 incidents for this tenant
    recent_incidents_stmt = select(Incident).where(
        Incident.org_id == current_org.id,
        Incident.project_id == current_project.id,
        Incident.severity.in_([IncidentSeverity.P1.value, IncidentSeverity.P2.value]),
    )
    inc_res = await db.execute(recent_incidents_stmt)
    has_incidents = len(inc_res.scalars().all()) > 0

    # Only use evidence observed on this revision.
    latest_existing = max(
        (a for a in pr.analyses if a.commit_sha == pr.head_sha),
        key=lambda a: a.created_at,
        default=None,
    )
    files = (latest_existing.details or {}).get("files") if latest_existing else None
    if not files:
        raise HTTPException(status_code=409, detail="No changed files available for this revision")

    service_name = pr.repository.name if pr.repository else None

    # Evaluate risk score & blast radius
    risk_level, risk_score, summary, rules = DeterministicRiskEngine().evaluate(
        files_changed=files,
        has_previous_incidents=has_incidents,
        service_name=service_name,
    )
    blast = BlastRadiusAnalyzer().analyze(
        files_changed=files,
        repository_name=pr.repository.full_name if pr.repository else None,
        service_name=service_name,
    )

    new_analysis = PRAnalysis(
        org_id=current_org.id,
        pull_request_id=pr.id,
        commit_sha=pr.head_sha or "HEAD",
        status=AnalysisStatus.COMPLETED.value,
        risk_level=risk_level,
        risk_score=risk_score,
        summary=summary,
        risk_factors=rules,
        blast_radius=blast,
        details={
            "rules_triggered": rules,
            "files": files,
            "head_branch": pr.head_branch,
            "base_branch": pr.base_branch,
            "blast_radius": blast,
            "reanalyzed_at": datetime.now(UTC).isoformat(),
        },
        feedback_status="skipped",
        completed_at=datetime.now(UTC),
    )
    db.add(new_analysis)
    await db.commit()
    await db.refresh(new_analysis)

    return PRAnalysisSummary(
        id=new_analysis.id,
        commit_sha=new_analysis.commit_sha,
        status=new_analysis.status,
        risk_level=new_analysis.risk_level,
        risk_score=new_analysis.risk_score,
        summary=new_analysis.summary,
        risk_factors=new_analysis.risk_factors or rules,
        blast_radius=new_analysis.blast_radius or blast,
        completed_at=new_analysis.completed_at,
    )
