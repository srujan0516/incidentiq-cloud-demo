from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.deployment import Deployment
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project, Repository, Service
from app.domains.deployments.schemas import DeploymentCreate, DeploymentResponse

router = APIRouter()


@router.post(
    "",
    response_model=DeploymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a deployment from CI/CD pipeline",
)
async def record_deployment(
    payload: DeploymentCreate,
    current_project: Annotated[Project, Depends(require_current_project)],
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Record a code deployment, linking repository, commit, service, environment, and release status."""
    service_id = None
    if payload.service_slug:
        svc_stmt = select(Service).where(
            Service.org_id == current_org.id,
            Service.project_id == current_project.id,
            (Service.slug == payload.service_slug) | (Service.name == payload.service_slug),
        )
        svc_res = await db.execute(svc_stmt)
        svc = svc_res.scalars().first()
        if not svc:
            raise HTTPException(404, "Unknown project service")
        service_id = svc.id

    repository_id = None
    if payload.repo_full_name:
        repo_stmt = select(Repository).where(
            Repository.org_id == current_org.id,
            Repository.project_id == current_project.id,
            Repository.full_name == payload.repo_full_name,
        )
        repo_res = await db.execute(repo_stmt)
        repo = repo_res.scalars().first()
        if not repo:
            raise HTTPException(404, "Unknown project repository")
        repository_id = repo.id
    if not service_id and not repository_id:
        raise HTTPException(422, "Choose a service or repository")

    deployment = Deployment(
        org_id=current_org.id,
        service_id=service_id,
        repository_id=repository_id,
        environment=payload.environment.lower(),
        commit_sha=payload.commit_sha,
        branch=payload.branch,
        status=payload.status.lower(),
        deployed_by=payload.deployed_by,
        deployment_time=payload.deployment_time or datetime.now(UTC),
        metadata_=payload.metadata,
    )
    db.add(deployment)
    await db.commit()
    await db.refresh(deployment)

    return DeploymentResponse(
        id=deployment.id,
        org_id=deployment.org_id,
        service_id=deployment.service_id,
        repository_id=deployment.repository_id,
        environment=deployment.environment,
        commit_sha=deployment.commit_sha,
        branch=deployment.branch,
        status=deployment.status,
        deployed_by=deployment.deployed_by,
        deployment_time=deployment.deployment_time,
        metadata=deployment.metadata_,
    )


@router.get(
    "",
    response_model=list[DeploymentResponse],
    summary="List recent deployments for tenant organization",
)
async def list_deployments(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    environment_filter: Annotated[str | None, Query(alias="environment")] = None,
    limit: Annotated[int, Query(le=100)] = 50,
):
    """List recent deployment history filtered by project and environment."""
    query = (
        select(Deployment)
        .where(Deployment.org_id == current_org.id)
        .where(
            or_(
                Deployment.service.has(Service.project_id == current_project.id),
                Deployment.repository.has(Repository.project_id == current_project.id),
            )
        )
        .order_by(Deployment.deployment_time.desc())
        .limit(limit)
    )

    if environment_filter:
        query = query.where(Deployment.environment == environment_filter.lower())

    res = await db.execute(query)
    deployments = res.scalars().all()

    return [
        DeploymentResponse(
            id=d.id,
            org_id=d.org_id,
            service_id=d.service_id,
            repository_id=d.repository_id,
            environment=d.environment,
            commit_sha=d.commit_sha,
            branch=d.branch,
            status=d.status,
            deployed_by=d.deployed_by,
            deployment_time=d.deployment_time,
            metadata=d.metadata_,
        )
        for d in deployments
    ]
