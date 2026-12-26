"""Incident Evidence Domain Model."""

import enum
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.deployment import Deployment
    from app.core.models.incident import Incident
    from app.core.models.project import Service


class EvidenceType(str, enum.Enum):
    """Classification of incident evidence artifacts."""

    ALERT = "alert"
    LOG = "log"
    METRIC = "metric"
    DEPLOYMENT = "deployment"
    COMMIT = "commit"
    CODE_CHANGE = "code_change"
    CONFIG = "config"
    KNOWLEDGE = "knowledge"


class Evidence(Base):
    """Normalized evidence record supporting multi-source telemetry and pgvector embeddings."""

    __tablename__ = "evidences"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("deployments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    evidence_type: Mapped[str] = mapped_column(
        String(50), default=EvidenceType.ALERT.value, nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reliability_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False, index=True
    )
    embedding = mapped_column(Vector(384), nullable=True)

    # Relationships
    incident: Mapped["Incident"] = relationship("Incident", back_populates="evidences")
    deployment: Mapped["Deployment"] = relationship("Deployment")
    service: Mapped["Service"] = relationship("Service")

    __table_args__ = (
        Index("ix_evidence_org_incident", "org_id", "incident_id"),
        Index("ix_evidence_org_type_time", "org_id", "evidence_type", "timestamp"),
        Index("ix_evidence_org_service", "org_id", "service_id"),
    )
