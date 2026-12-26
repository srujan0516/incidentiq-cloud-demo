"""Multi-Tenant Core Entity Router (Projects, Services, Repositories, Members)."""

import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.code_health import CodeReview
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project, Repository, Service
from app.core.tenancy.schemas import (
    AddMemberRequest,
    FirstMonitor,
    MemberResponse,
    ProjectCreate,
    ProjectResponse,
    ProjectSummary,
    ProjectUpdate,
    RepositoryCreate,
    RepositoryResponse,
    ServiceCreate,
    ServiceResponse,
    ServiceUpdate,
)

router = APIRouter()


def _slugify(text: str) -> str:
    s = text.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s_-]+", "-", s)
    return s.strip("-") or "item"


# ---------------------------------------------------------------------------
# Organization Endpoints
# ---------------------------------------------------------------------------
@router.get("/current", summary="Get details of active tenant organization")
async def get_current_org_details(
    current_org: Annotated[Organization, Depends(get_current_org)],
):
    return {
        "id": current_org.id,
        "name": current_org.name,
        "slug": current_org.slug,
        "is_active": current_org.is_active,
        "created_at": current_org.created_at,
    }


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------
@router.get(
    "/projects", response_model=list[ProjectSummary], summary="List projects for active tenant"
)
async def list_projects(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # One scoped inventory query. Do not load telemetry or review JSON to choose
    # the first monitored project, even for accounts with hundreds of projects.
    inventory = (
        select(
            Service.project_id,
            func.count().label("services"),
            func.count().filter(Service.is_active.is_(True), Service.health_check_url != "").label("monitors"),
        )
        .where(Service.org_id == current_org.id)
        .group_by(Service.project_id)
        .subquery()
    )
    reviewed = select(CodeReview.id).where(CodeReview.project_id == Project.id).exists()
    stmt = (
        select(Project, inventory.c.services, inventory.c.monitors, reviewed)
        .outerjoin(inventory, inventory.c.project_id == Project.id)
        .where(Project.org_id == current_org.id)
        .order_by(Project.name, Project.id)
    )
    return [
        ProjectSummary(
            **ProjectResponse.model_validate(project, from_attributes=True).model_dump(),
            service_count=services or 0,
            monitor_count=monitors or 0,
            has_code_review=has_review,
        )
        for project, services, monitors, has_review in await db.execute(stmt)
    ]


@router.post("/first-monitor", response_model=ProjectResponse, status_code=201)
async def create_first_monitor(
    payload: FirstMonitor,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Create the first workspace and monitor atomically. Retrying cannot add a second project."""
    await db.execute(
        select(Organization.id).where(Organization.id == current_org.id).with_for_update()
    )
    if await db.scalar(select(Project.id).where(Project.org_id == current_org.id).limit(1)):
        raise HTTPException(409, "A project already exists. Refresh to use it.")
    project = Project(
        name=payload.project_name,
        slug=_slugify(payload.project_name),
        org_id=current_org.id,
        alert_email=payload.alert_email,
    )
    db.add(project)
    await db.flush()
    db.add(
        Service(
            project_id=project.id,
            org_id=current_org.id,
            name=payload.name,
            slug=_slugify(payload.name),
            health_check_url=payload.health_check_url,
            check_interval_seconds=payload.check_interval_seconds,
            is_active=True,
        )
    )
    await db.commit()
    await db.refresh(project)
    return project


@router.post(
    "/projects",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project under active tenant",
)
async def create_project(
    payload: ProjectCreate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    base_slug = _slugify(payload.name)
    slug = base_slug
    counter = 1
    while True:
        stmt = select(Project).where(Project.org_id == current_org.id, Project.slug == slug)
        res = await db.execute(stmt)
        if not res.scalars().first():
            break
        slug = f"{base_slug}-{counter}"
        counter += 1

    project = Project(
        org_id=current_org.id,
        name=payload.name,
        slug=slug,
        description=payload.description,
        live_url=payload.live_url,
        git_repo_url=payload.git_repo_url,
        alert_email=payload.alert_email,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


@router.patch(
    "/projects/{project_id}",
    response_model=ProjectResponse,
    summary="Update project details",
)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    stmt = select(Project).where(Project.id == project_id, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    project = res.scalars().first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in current organization",
        )
    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    if payload.live_url is not None:
        project.live_url = payload.live_url
    if payload.git_repo_url is not None:
        project.git_repo_url = payload.git_repo_url
    if "alert_email" in payload.model_fields_set:
        project.alert_email = payload.alert_email

    await db.commit()
    await db.refresh(project)
    return project


@router.get(
    "/projects/{project_id}",
    response_model=ProjectResponse,
    summary="Get project by ID",
)
async def get_project(
    project_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = select(Project).where(Project.id == project_id, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    project = res.scalars().first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in current organization",
        )
    return project


@router.delete(
    "/projects/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
)
async def delete_project(
    project_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ADMIN))],
):
    stmt = select(Project).where(Project.id == project_id, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    project = res.scalars().first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in current organization",
        )
    await db.delete(project)
    await db.commit()
    return None


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------
@router.get(
    "/services",
    response_model=list[ServiceResponse],
    summary="List microservices for active tenant",
)
async def list_services(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    current_project: Annotated[Project, Depends(require_current_project)],
):
    stmt = select(Service).where(
        Service.org_id == current_org.id, Service.project_id == current_project.id
    )
    stmt = stmt.order_by(Service.name)
    res = await db.execute(stmt)
    return res.scalars().all()


@router.get(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="Get service by ID",
)
async def get_service(
    current_project: Annotated[Project, Depends(require_current_project)],
    service_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = select(Service).where(
        Service.id == service_id,
        Service.org_id == current_org.id,
        Service.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    service = res.scalars().first()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found in current organization",
        )
    return service


@router.post(
    "/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new service under a project",
)
async def create_service(
    payload: ServiceCreate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    # Verify project belongs to tenant
    proj_stmt = select(Project).where(
        Project.id == payload.project_id, Project.org_id == current_org.id
    )
    proj_res = await db.execute(proj_stmt)
    if not proj_res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in current organization",
        )

    base_slug = _slugify(payload.name)
    slug = base_slug
    counter = 1
    while True:
        stmt = select(Service).where(Service.org_id == current_org.id, Service.slug == slug)
        res = await db.execute(stmt)
        if not res.scalars().first():
            break
        slug = f"{base_slug}-{counter}"
        counter += 1

    service = Service(
        org_id=current_org.id,
        project_id=payload.project_id,
        name=payload.name,
        slug=slug,
        tier=payload.tier,
        description=payload.description,
        health_check_url=payload.health_check_url,
        check_interval_seconds=payload.check_interval_seconds or 30,
        is_active=True,
    )
    db.add(service)
    await db.commit()
    await db.refresh(service)
    return service


@router.patch(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="Update an existing service",
)
async def update_service(
    current_project: Annotated[Project, Depends(require_current_project)],
    service_id: uuid.UUID,
    payload: ServiceUpdate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    stmt = select(Service).where(
        Service.id == service_id,
        Service.org_id == current_org.id,
        Service.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    service = res.scalars().first()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found in current organization",
        )

    if payload.name is not None:
        service.name = payload.name
    if payload.tier is not None:
        service.tier = payload.tier
    if payload.description is not None:
        service.description = payload.description
    if payload.health_check_url is not None:
        service.health_check_url = payload.health_check_url
    if payload.check_interval_seconds is not None:
        service.check_interval_seconds = payload.check_interval_seconds
    if payload.is_active is not None:
        service.is_active = payload.is_active

    await db.commit()
    await db.refresh(service)
    return service


@router.delete(
    "/services/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a service",
)
async def delete_service(
    current_project: Annotated[Project, Depends(require_current_project)],
    service_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    stmt = select(Service).where(
        Service.id == service_id,
        Service.org_id == current_org.id,
        Service.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    service = res.scalars().first()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found in current organization",
        )
    await db.delete(service)
    await db.commit()
    return None


# ---------------------------------------------------------------------------
# Repositories
# ---------------------------------------------------------------------------
@router.get(
    "/repositories", response_model=list[RepositoryResponse], summary="List connected repositories"
)
async def list_repositories(
    current_project: Annotated[Project, Depends(require_current_project)],
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = (
        select(Repository)
        .where(Repository.org_id == current_org.id, Repository.project_id == current_project.id)
        .order_by(Repository.full_name)
    )
    res = await db.execute(stmt)
    return res.scalars().all()


@router.post(
    "/repositories",
    response_model=RepositoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Connect a Git repository to active tenant",
)
async def create_repository(
    current_project: Annotated[Project, Depends(require_current_project)],
    payload: RepositoryCreate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    if payload.project_id and payload.project_id != current_project.id:
        raise HTTPException(400, "Project mismatch")
    # Check if already connected in this org
    existing_stmt = select(Repository).where(
        Repository.org_id == current_org.id,
        (Repository.github_repo_id == payload.github_repo_id)
        | (Repository.full_name == payload.full_name),
    )
    existing_res = await db.execute(existing_stmt)
    if existing_res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Repository already connected"
        )

    repo = Repository(
        org_id=current_org.id,
        project_id=current_project.id,
        github_repo_id=payload.github_repo_id,
        name=payload.name,
        full_name=payload.full_name,
        default_branch=payload.default_branch,
        clone_url=payload.clone_url,
        is_active=True,
    )
    db.add(repo)
    await db.commit()
    await db.refresh(repo)
    return repo


# ---------------------------------------------------------------------------
# Members & RBAC
# ---------------------------------------------------------------------------
@router.get(
    "/members", response_model=list[MemberResponse], summary="List members in current organization"
)
async def list_members(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = (
        select(OrganizationMember)
        .where(OrganizationMember.org_id == current_org.id)
        .options(selectinload(OrganizationMember.user))
    )
    res = await db.execute(stmt)
    members = res.scalars().all()
    return [
        MemberResponse(
            id=m.id,
            user_id=m.user.id,
            email=m.user.email,
            username=getattr(m.user, "username", None),
            full_name=m.user.full_name,
            role=m.role,
            created_at=m.created_at,
        )
        for m in members
    ]


@router.post(
    "/members",
    response_model=MemberResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an existing user to the organization with a specific role",
)
async def add_member(
    payload: AddMemberRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ADMIN))],
):
    # Find user by email or username
    user = None
    query_ident = (payload.username_or_email or payload.username or payload.email or "").strip()
    if query_ident:
        user_stmt = select(User).where((User.email == query_ident) | (User.username == query_ident))
        user_res = await db.execute(user_stmt)
        user = user_res.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found with provided email or username",
        )

    # Check if already a member
    mem_stmt = select(OrganizationMember).where(
        OrganizationMember.org_id == current_org.id, OrganizationMember.user_id == user.id
    )
    mem_res = await db.execute(mem_stmt)
    if mem_res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this workspace",
        )

    member = OrganizationMember(
        org_id=current_org.id,
        user_id=user.id,
        role=payload.role,
    )
    db.add(member)
    await db.commit()
    await db.refresh(member)

    return MemberResponse(
        id=member.id,
        user_id=user.id,
        email=user.email,
        username=getattr(user, "username", None),
        full_name=user.full_name,
        role=member.role,
        created_at=member.created_at,
    )


@router.get(
    "/projects/{project_id}/collaborators",
    response_model=list[MemberResponse],
    summary="List collaborators for a project",
)
async def list_project_collaborators(
    project_id: uuid.UUID,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Validate project exists
    stmt = select(Project).where(Project.id == project_id, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    if not res.scalars().first():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    mem_stmt = (
        select(OrganizationMember)
        .where(OrganizationMember.org_id == current_org.id)
        .options(selectinload(OrganizationMember.user))
    )
    mem_res = await db.execute(mem_stmt)
    members = mem_res.scalars().all()
    return [
        MemberResponse(
            id=m.id,
            user_id=m.user.id,
            email=m.user.email,
            username=getattr(m.user, "username", None),
            full_name=m.user.full_name,
            role=m.role,
            created_at=m.created_at,
        )
        for m in members
    ]


@router.post(
    "/projects/{project_id}/collaborators",
    response_model=MemberResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Admin only. Grant access to the entire organization",
)
async def add_project_collaborator(
    project_id: uuid.UUID,
    payload: AddMemberRequest,
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ADMIN))],
):
    stmt = select(Project).where(Project.id == project_id, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    if not res.scalars().first():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    return await add_member(payload, current_org, db, _role)
