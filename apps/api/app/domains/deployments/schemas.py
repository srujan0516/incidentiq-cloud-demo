"""Deployments Request & Response Schemas."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import AwareDatetime, BaseModel, Field

from app.core.models.deployment import DeploymentStatus


class DeploymentCreate(BaseModel):
    deployment_time: AwareDatetime | None = None
    service_slug: str | None = None
    repo_full_name: str | None = None
    environment: str = Field("production", description="production, staging, development")
    commit_sha: str = Field(..., min_length=7, max_length=100)
    branch: str = "main"
    status: DeploymentStatus = Field(
        DeploymentStatus.SUCCESS, description="triggered, in_progress, success, failed, rolled_back"
    )
    deployed_by: str = "ci/cd"
    metadata: dict[str, Any] | None = None


class DeploymentResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    service_id: uuid.UUID | None
    repository_id: uuid.UUID | None
    environment: str
    commit_sha: str
    branch: str
    status: str
    deployed_by: str
    deployment_time: datetime
    metadata: dict[str, Any] | None
