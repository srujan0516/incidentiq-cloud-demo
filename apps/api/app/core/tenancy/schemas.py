"""Tenancy Pydantic Request and Response Schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, HttpUrl, TypeAdapter, field_validator


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    description: str | None = None
    live_url: str | None = None
    git_repo_url: str | None = None
    alert_email: EmailStr | None = None


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=255)
    description: str | None = None
    live_url: str | None = None
    git_repo_url: str | None = None
    alert_email: EmailStr | None = None


class ProjectResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    live_url: str | None = None
    git_repo_url: str | None = None
    alert_email: str | None = None
    created_at: datetime


class ProjectSummary(ProjectResponse):
    service_count: int
    monitor_count: int
    has_code_review: bool


class MonitorInput(BaseModel):
    @field_validator("health_check_url", check_fields=False)
    @classmethod
    def validate_endpoint(cls, value: str | None) -> str | None:
        if not value:
            return value
        url = TypeAdapter(HttpUrl).validate_python(value)
        if url.username or url.password or len(value) > 500:
            raise ValueError(
                "Use an HTTP(S) endpoint without embedded credentials, up to 500 characters"
            )
        return value


class FirstMonitor(MonitorInput):
    health_check_url: str = Field(..., min_length=8, max_length=500)
    name: str = Field(..., min_length=2, max_length=255)
    project_name: str = Field("My first project", min_length=2, max_length=255)
    check_interval_seconds: int = Field(30, ge=5, le=86400)
    alert_email: EmailStr | None = None


class ServiceCreate(MonitorInput):
    project_id: uuid.UUID
    name: str = Field(..., min_length=2, max_length=255)
    tier: str = Field("tier-1", description="tier-1, tier-2, tier-3")
    description: str | None = None
    health_check_url: str | None = None
    check_interval_seconds: int = Field(30, ge=5, le=86400)


class ServiceUpdate(MonitorInput):
    name: str | None = Field(None, min_length=2, max_length=255)
    tier: str | None = None
    description: str | None = None
    health_check_url: str | None = None
    check_interval_seconds: int | None = Field(None, ge=5, le=86400)
    is_active: bool | None = None


class ServiceResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    slug: str
    tier: str
    description: str | None
    health_check_url: str | None = None
    check_interval_seconds: int = 30
    is_active: bool = True
    created_at: datetime


class RepositoryCreate(BaseModel):
    project_id: uuid.UUID | None = None
    github_repo_id: int
    name: str
    full_name: str
    default_branch: str = "main"
    clone_url: str | None = None


class RepositoryResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    project_id: uuid.UUID | None
    github_repo_id: int
    name: str
    full_name: str
    default_branch: str
    clone_url: str | None
    is_active: bool
    created_at: datetime


class MemberResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    username: str | None = None
    full_name: str
    role: str
    created_at: datetime


class AddMemberRequest(BaseModel):
    email: str | None = None
    username: str | None = None
    username_or_email: str | None = None
    role: Literal["admin", "engineer", "viewer"] = "engineer"
