"""Project-Level Notification Configuration Domain Models."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import Base


class NotificationEventType(str, enum.Enum):
    """Notification event trigger types."""

    P1_INCIDENT = "p1_incident"
    P2_INCIDENT = "p2_incident"
    P3_INCIDENT = "p3_incident"
    HIGH_RISK_PR = "high_risk_pr"
    INCIDENT_RECOVERED = "incident_recovered"
    RCA_COMPLETED = "rca_completed"


class NotificationRecipient(Base):
    """Project-level notification recipient (up to 3 per project)."""

    __tablename__ = "notification_recipients"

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
    name: Mapped[str] = mapped_column(
        String(255), nullable=False
    )  # e.g., "Engineering Team", "DevOps"
    email: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "email", name="uq_project_recipient_email"),
        Index("ix_notification_recipients_project", "project_id"),
    )


class NotificationRule(Base):
    """Event-to-recipient routing rule scoped to a project."""

    __tablename__ = "notification_rules"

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
    event_type: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )  # p1_incident, p2_incident, etc.
    recipient_ids: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )  # list of NotificationRecipient UUID strings
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("project_id", "event_type", name="uq_project_event_rule"),
        Index("ix_notification_rules_project", "project_id"),
    )


class NotificationDelivery(Base):
    """One outbox record per project, event and destination."""

    __tablename__ = "notification_deliveries"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    recipient: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20))
    event_type: Mapped[str] = mapped_column(String(50))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid())
    state: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid())
    __table_args__ = (Index("ix_delivery_due", "state", "available_at"),)
