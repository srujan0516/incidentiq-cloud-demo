"""Authentication Router."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import get_current_user
from app.core.auth.schemas import (
    OrgSummary,
    RefreshTokenRequest,
    TokenResponse,
    UserLoginRequest,
    UserMeResponse,
    UserRegisterRequest,
)
from app.core.auth.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.config import settings
from app.core.db.session import get_db
from app.core.models.organization import Organization, OrganizationMember, Role, User

router = APIRouter()


def _slugify(text: str) -> str:
    """Generate URL-safe slug from organization name."""
    s = text.lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"[\s_-]+", "-", s)
    return s.strip("-") or "org"


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
async def register(
    payload: UserRegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """Register a new user, auto-provision their initial organization, and issue JWT tokens."""
    # Check if email is already taken
    existing_user_stmt = select(User).where(User.email == payload.email)
    existing_res = await db.execute(existing_user_stmt)
    if existing_res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email address already exists",
        )

    # Hash password
    hashed_pwd = hash_password(payload.password)

    # Derive username
    desired_username = payload.username or payload.email.split("@")[0].lower()
    desired_username = re.sub(r"[^\w-]", "", desired_username) or "user"
    base_user = desired_username
    counter = 1
    while True:
        check_u = await db.execute(select(User).where(User.username == desired_username))
        if not check_u.scalars().first():
            break
        desired_username = f"{base_user}{counter}"
        counter += 1

    # Create User
    user = User(
        email=payload.email,
        username=desired_username,
        hashed_password=hashed_pwd,
        full_name=payload.full_name,
        is_active=True,
        is_superuser=False,
    )
    db.add(user)
    await db.flush()  # Generates user.id

    # Create initial Organization
    org_name = payload.org_name or f"{payload.full_name}'s Team"
    base_slug = _slugify(org_name)
    slug = base_slug

    # Check slug collision
    slug_count = 1
    while True:
        check_slug_stmt = select(Organization).where(Organization.slug == slug)
        res = await db.execute(check_slug_stmt)
        if not res.scalars().first():
            break
        slug = f"{base_slug}-{slug_count}"
        slug_count += 1

    org = Organization(name=org_name, slug=slug, is_active=True)
    db.add(org)
    await db.flush()  # Generates org.id

    # Assign user as Organization ADMIN
    membership = OrganizationMember(
        org_id=org.id,
        user_id=user.id,
        role=Role.ADMIN.value,
    )
    db.add(membership)
    await db.commit()

    # Issue JWTs
    token_data = {"sub": str(user.id), "email": user.email, "org_id": str(org.id)}
    access_token = create_access_token(token_data)
    refresh_token = create_refresh_token(token_data)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and obtain JWT tokens",
)
async def login(
    payload: UserLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """Verify user credentials and return access + refresh tokens."""
    ident = payload.identifier
    if not ident:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Username or email is required",
        )

    stmt = (
        select(User)
        .where((User.email == ident) | (User.username == ident))
        .options(selectinload(User.memberships))
    )
    res = await db.execute(stmt)
    user = res.scalars().first()

    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    primary_org_id = str(user.memberships[0].org_id) if user.memberships else None

    token_data = {"sub": str(user.id), "email": user.email, "org_id": primary_org_id}
    access_token = create_access_token(token_data)
    refresh_token = create_refresh_token(token_data)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh an expired access token",
)
async def refresh_token_endpoint(
    payload: RefreshTokenRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """Exchange a valid refresh token for a fresh access token."""
    decoded = decode_token(payload.refresh_token, is_refresh=True)
    user_id = decoded.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    stmt = select(User).where(User.id == user_id)
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    token_data = {"sub": str(user.id), "email": user.email, "org_id": decoded.get("org_id")}
    new_access_token = create_access_token(token_data)
    new_refresh_token = create_refresh_token(token_data)

    return TokenResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.get(
    "/me",
    response_model=UserMeResponse,
    summary="Get current user profile and organization memberships",
)
async def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserMeResponse:
    """Return the profile and organizations for the authenticated user."""
    orgs = [
        OrgSummary(
            id=m.organization.id,
            name=m.organization.name,
            slug=m.organization.slug,
            role=m.role,
        )
        for m in current_user.memberships
        if m.organization is not None
    ]

    return UserMeResponse(
        id=current_user.id,
        email=current_user.email,
        username=getattr(current_user, "username", None),
        full_name=current_user.full_name,
        is_active=current_user.is_active,
        is_superuser=current_user.is_superuser,
        organizations=orgs,
    )
