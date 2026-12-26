"""Authentication Pydantic Request & Response Schemas."""

import uuid

from pydantic import BaseModel, Field


class UserRegisterRequest(BaseModel):
    """Payload for user registration."""

    email: str = Field(
        ..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", description="Valid email address"
    )
    password: str = Field(..., min_length=8, description="Minimum 8 characters")
    full_name: str = Field(..., min_length=2)
    username: str | None = Field(None, min_length=2, max_length=100, description="Unique username")
    org_name: str | None = Field(None, description="Optional organization name to create")


class UserLoginRequest(BaseModel):
    """Payload for user login."""

    email: str | None = Field(None, description="User email address or username")
    username: str | None = Field(None, description="Unique username")
    username_or_email: str | None = Field(None, description="Username or email identifier")
    password: str

    @property
    def identifier(self) -> str:
        return (self.username_or_email or self.username or self.email or "").strip()


class RefreshTokenRequest(BaseModel):
    """Payload for refreshing an expired access token."""

    refresh_token: str


class TokenResponse(BaseModel):
    """Access and refresh token pair."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class OrgSummary(BaseModel):
    """Organization membership summary."""

    id: uuid.UUID
    name: str
    slug: str
    role: str


class UserMeResponse(BaseModel):
    """Current authenticated user profile and organizations."""

    id: uuid.UUID
    email: str
    username: str | None = None
    full_name: str
    is_active: bool
    is_superuser: bool
    organizations: list[OrgSummary]
