"""Pull Request and Change Analysis Models."""

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.project import Repository


class RiskLevel(str, enum.Enum):
    """Change risk classification."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AnalysisStatus(str, enum.Enum):
    """PR analysis pipeline lifecycle status."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class FeedbackStatus(str, enum.Enum):
    """GitHub Check Run and comment delivery status."""

    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"


class PullRequest(Base):
    """Pull Request metadata synchronized from GitHub webhooks."""

    __tablename__ = "pull_requests"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    author: Mapped[str] = mapped_column(String(255), nullable=False)
    state: Mapped[str] = mapped_column(
        String(50), default="open", nullable=False
    )  # open, closed, merged
    head_sha: Mapped[str] = mapped_column(String(100), nullable=False)
    base_sha: Mapped[str] = mapped_column(String(100), nullable=False)
    head_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    base_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    html_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    repository: Mapped["Repository"] = relationship("Repository", back_populates="pull_requests")
    analyses: Mapped[list["PRAnalysis"]] = relationship(
        "PRAnalysis", back_populates="pull_request", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("repository_id", "pr_number", name="uq_repo_pr_number"),
        Index("ix_pr_repo_lookup", "repository_id", "pr_number"),
    )


class PRAnalysis(Base):
    """Change risk analysis record executed for a specific PR commit."""

    __tablename__ = "pr_analyses"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("pull_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commit_sha: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(50), default=AnalysisStatus.PENDING.value, nullable=False
    )
    risk_level: Mapped[str] = mapped_column(String(50), default=RiskLevel.LOW.value, nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0 to 100
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    risk_factors: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    blast_radius: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    feedback_status: Mapped[str] = mapped_column(
        String(50), default=FeedbackStatus.QUEUED.value, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    pull_request: Mapped["PullRequest"] = relationship("PullRequest", back_populates="analyses")

    __table_args__ = (Index("ix_analysis_pr_commit", "pull_request_id", "commit_sha"),)
