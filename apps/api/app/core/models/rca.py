"""Incident Root Cause Analysis (RCA) Domain Model."""

import enum
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Float, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.deployment import Deployment
    from app.core.models.incident import Incident
    from app.core.models.pull_request import PullRequest


class RCAStatus(str, enum.Enum):
    """Investigation status of the RCA record."""

    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"
    DEGRADED = "degraded"


class IncidentRCA(Base):
    """Structured AI Root Cause Analysis grounded by evidence."""

    __tablename__ = "incident_rcas"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(50), default=RCAStatus.COMPLETED.value, nullable=False, index=True
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    impact: Mapped[str] = mapped_column(Text, nullable=False)
    timeline_interpretation: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause_candidates: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    probable_root_cause: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_evidence_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    contradicting_evidence_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    affected_services: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    related_deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("deployments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    related_pr_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("pull_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    confidence_factors: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    uncertainty_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    immediate_remediation: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    long_term_prevention: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    validation_steps: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    raw_llm_response: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # Relationships
    incident: Mapped["Incident"] = relationship("Incident", back_populates="rcas")
    related_deployment: Mapped["Deployment"] = relationship("Deployment")
    related_pr: Mapped["PullRequest"] = relationship("PullRequest")

    __table_args__ = (
        Index("ix_rca_org_incident", "org_id", "incident_id"),
        Index("ix_rca_incident_created", "incident_id", "created_at"),
    )
