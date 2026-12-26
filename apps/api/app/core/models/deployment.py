"""Deployment and CI/CD Tracking Models."""

import enum
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.project import Repository, Service


class DeploymentEnvironment(str, enum.Enum):
    """Target environment for deployment."""

    PRODUCTION = "production"
    STAGING = "staging"
    DEVELOPMENT = "development"


class DeploymentStatus(str, enum.Enum):
    """Execution status of a deployment."""

    TRIGGERED = "triggered"
    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class Deployment(Base):
    """Deployment record correlating repository commit, service, environment, and release status."""

    __tablename__ = "deployments"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    environment: Mapped[str] = mapped_column(
        String(50), default=DeploymentEnvironment.PRODUCTION.value, nullable=False, index=True
    )
    commit_sha: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String(255), default="main", nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), default=DeploymentStatus.SUCCESS.value, nullable=False, index=True
    )
    deployed_by: Mapped[str] = mapped_column(String(255), default="ci/cd", nullable=False)
    deployment_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False, index=True
    )
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)

    # Relationships
    service: Mapped["Service"] = relationship("Service", back_populates="deployments")
    repository: Mapped["Repository"] = relationship("Repository", back_populates="deployments")

    __table_args__ = (Index("ix_deployments_env_time", "environment", "deployment_time"),)
