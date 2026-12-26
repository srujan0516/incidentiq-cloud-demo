"""Engineering Knowledge and Institutional Memory Domain Model."""

import enum
import uuid
from typing import TYPE_CHECKING, Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.incident import Incident
    from app.core.models.organization import User
    from app.core.models.project import Service


class KnowledgeCategory(str, enum.Enum):
    """Classification of engineering knowledge."""

    ROOT_CAUSE = "root_cause"
    RESOLUTION = "resolution"
    PREVENTION = "prevention"
    PATTERN = "pattern"
    RUNBOOK = "runbook"


class VerificationStatus(str, enum.Enum):
    """Trust and verification state of an institutional memory item."""

    UNVERIFIED = "unverified"
    SYSTEM_GENERATED = "system_generated"
    HUMAN_CONFIRMED = "human_confirmed"
    VERIFIED = "verified"


class EngineeringKnowledge(Base):
    """Institutional engineering memory record supporting vector similarity retrieval."""

    __tablename__ = "engineering_knowledge"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    service_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("services.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("incidents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(50), default=KnowledgeCategory.PATTERN.value, nullable=False, index=True
    )
    verification_status: Mapped[str] = mapped_column(
        String(50), default=VerificationStatus.SYSTEM_GENERATED.value, nullable=False, index=True
    )
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    embedding = mapped_column(Vector(384), nullable=True)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)

    # Relationships
    service: Mapped["Service"] = relationship("Service")
    incident: Mapped["Incident"] = relationship("Incident")
    verified_by: Mapped["User"] = relationship("User")

    __table_args__ = (
        Index("ix_knowledge_org_cat", "org_id", "category"),
        Index("ix_knowledge_org_status", "org_id", "verification_status"),
        Index("ix_knowledge_org_service", "org_id", "service_id"),
    )
