"""Project, Service, and Repository Models."""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.deployment import Deployment
    from app.core.models.incident import Incident
    from app.core.models.organization import Organization
    from app.core.models.pull_request import PullRequest


class Project(Base):
    """Project container for grouping microservices and repositories under an Organization."""

    __tablename__ = "projects"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    live_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    git_repo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    alert_email: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Relationships
    organization: Mapped["Organization"] = relationship("Organization", back_populates="projects")
    services: Mapped[list["Service"]] = relationship(
        "Service", back_populates="project", cascade="all, delete-orphan"
    )
    repositories: Mapped[list["Repository"]] = relationship(
        "Repository", back_populates="project", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_org_project_slug"),)


class Service(Base):
    """Microservice or application component."""

    __tablename__ = "services"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    tier: Mapped[str] = mapped_column(
        String(50), default="tier-1", nullable=False
    )  # tier-1, tier-2, tier-3
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    health_check_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    check_interval_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    project: Mapped["Project"] = relationship("Project", back_populates="services")
    deployments: Mapped[list["Deployment"]] = relationship(
        "Deployment", back_populates="service", cascade="all, delete-orphan"
    )
    incidents: Mapped[list["Incident"]] = relationship("Incident", back_populates="service")

    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_org_service_slug"),)


class Repository(Base):
    """Connected Git repository (GitHub)."""

    __tablename__ = "repositories"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    github_repo_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)  # owner/repo
    default_branch: Mapped[str] = mapped_column(String(100), default="main", nullable=False)
    clone_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    project: Mapped["Project"] = relationship("Project", back_populates="repositories")
    pull_requests: Mapped[list["PullRequest"]] = relationship(
        "PullRequest", back_populates="repository", cascade="all, delete-orphan"
    )
    deployments: Mapped[list["Deployment"]] = relationship(
        "Deployment", back_populates="repository"
    )

    __table_args__ = (
        UniqueConstraint("org_id", "github_repo_id", name="uq_org_github_repo_id"),
        UniqueConstraint("org_id", "full_name", name="uq_org_repo_fullname"),
    )
