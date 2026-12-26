"""FastAPI Authentication and Multi-Tenant RBAC Dependencies."""

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, joinedload

from app.core.auth.security import decode_token
from app.core.db.session import get_db
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project

# Bearer token extractor
security_scheme = HTTPBearer(auto_error=True)

# Role privilege ranking (higher index = higher privilege)
ROLE_HIERARCHY = {
    Role.VIEWER.value: 1,
    Role.ENGINEER.value: 2,
    Role.ADMIN.value: 3,
}


async def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials, Depends(security_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """Validate bearer access token and return active User instance."""
    token = creds.credentials
    payload = decode_token(token, is_refresh=False)
    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token subject missing",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(user_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID format in token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check current membership on every request in one round trip. Password
    # material is needed only during sign-in, never for bearer authentication.
    stmt = (
        select(User)
        .where(User.id == user_uuid)
        .options(
            defer(User.hashed_password),
            joinedload(User.memberships).joinedload(OrganizationMember.organization),
        )
    )
    result = await db.execute(stmt)
    user = result.unique().scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    return user


async def get_current_org(
    current_user: Annotated[User, Depends(get_current_user)],
    x_organization_id: Annotated[str | None, Header(alias="X-Organization-ID")] = None,
) -> Organization:
    """Resolve active tenant organization for the current request.

    If X-Organization-ID header is provided, verifies user membership in that org.
    Otherwise, defaults to the user's primary/first organization membership.
    """
    if not current_user.memberships:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not belong to any organization",
        )

    if x_organization_id:
        try:
            target_org_uuid = uuid.UUID(x_organization_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid X-Organization-ID header format",
            )

        # Verify user is a member of this specific org
        for member in current_user.memberships:
            if member.org_id == target_org_uuid:
                return member.organization

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not a member of the requested organization",
        )

    # Default to first active membership
    return current_user.memberships[0].organization


def require_role(min_role: Role):
    """Dependency factory that checks whether the user possesses the minimum required RBAC role."""

    async def _role_checker(
        current_user: Annotated[User, Depends(get_current_user)],
        current_org: Annotated[Organization, Depends(get_current_org)],
    ) -> OrganizationMember:
        if current_user.is_superuser:
            # Superusers bypass org-level role restrictions
            # Return synthetic or actual membership
            for m in current_user.memberships:
                if m.org_id == current_org.id:
                    return m
            # If superuser not explicitly a member, create a virtual ADMIN member representation
            return OrganizationMember(
                org_id=current_org.id, user_id=current_user.id, role=Role.ADMIN.value
            )

        # Look up role in active org
        user_role_str = None
        user_membership = None
        for m in current_user.memberships:
            if m.org_id == current_org.id:
                user_role_str = m.role
                user_membership = m
                break

        if not user_role_str or not user_membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: user is not a member of this organization",
            )

        user_level = ROLE_HIERARCHY.get(user_role_str, 0)
        required_level = ROLE_HIERARCHY.get(min_role.value, 0)

        if user_level < required_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: requires minimum role '{min_role.value}', your role is '{user_role_str}'",
            )

        return user_membership

    return _role_checker


async def get_optional_current_project(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    x_project_id: Annotated[str | None, Header(alias="X-Project-ID")] = None,
    project_id: Annotated[uuid.UUID | None, Query(alias="project_id")] = None,
) -> Project | None:
    """Resolve active project if X-Project-ID header or project_id query parameter is provided.

    Verifies that the project belongs to current_org. If not found or belongs to another org, raises 404.
    If neither header nor query param is supplied, returns None.
    """
    if x_project_id and project_id and x_project_id.lower() != str(project_id):
        raise HTTPException(status_code=400, detail="Conflicting project identifiers")
    target_id_str = x_project_id or (str(project_id) if project_id else None)
    if not target_id_str:
        return None

    try:
        project_uuid = uuid.UUID(target_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid project ID format",
        )

    stmt = select(Project).where(Project.id == project_uuid, Project.org_id == current_org.id)
    res = await db.execute(stmt)
    proj = res.scalars().first()
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in active organization",
        )
    return proj


async def require_current_project(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    x_project_id: Annotated[str | None, Header(alias="X-Project-ID")] = None,
    project_id: Annotated[uuid.UUID | None, Query(alias="project_id")] = None,
) -> Project:
    """Require an active project to be resolved and validated against current_org."""
    proj = await get_optional_current_project(
        current_org=current_org,
        db=db,
        x_project_id=x_project_id,
        project_id=project_id,
    )
    if not proj:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project context is required. Please provide X-Project-ID header or project_id query parameter.",
        )
    return proj
