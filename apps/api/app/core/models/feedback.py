"""Customer Feedback and Public Problem Report Models."""

import enum
import uuid

from sqlalchemy import ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import Base


class FeedbackStatus(str, enum.Enum):
    """Lifecycle status of customer problem report."""

    NEW = "new"
    CORRELATED = "correlated"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class CustomerFeedback(Base):
    """Customer-submitted problem report for an application/project."""

    __tablename__ = "customer_feedback"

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
    customer_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    area: Mapped[str] = mapped_column(String(100), nullable=False)  # e.g., Checkout, Login, Payments
    severity: Mapped[str] = mapped_column(String(50), default="degraded", nullable=False)  # blocking, degraded, minor
    feedback_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), default=FeedbackStatus.NEW.value, nullable=False, index=True
    )

    __table_args__ = (
        Index("ix_customer_feedback_project_status", "project_id", "status"),
        Index("ix_customer_feedback_created_at", "created_at"),
    )
