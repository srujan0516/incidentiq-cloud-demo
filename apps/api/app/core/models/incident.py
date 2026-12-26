"""Incident and Timeline Event Models."""

import enum
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db.base import Base

if TYPE_CHECKING:
    from app.core.models.evidence import Evidence
    from app.core.models.organization import Organization
    from app.core.models.project import Service
    from app.core.models.rca import IncidentRCA


class IncidentSeverity(str, enum.Enum):
    """Incident severity levels."""

    P1 = "P1"  # Critical outage / widespread failure
    P2 = "P2"  # Major degradation
    P3 = "P3"  # Moderate issue / partial failure
    P4 = "P4"  # Minor / cosmetic / non-critical


class IncidentStatus(str, enum.Enum):
    """Incident resolution lifecycle states."""

    TRIGGERED = "triggered"
    ACKNOWLEDGED = "acknowledged"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"


class IncidentSource(str, enum.Enum):
    """Originating source of the incident."""

    ALERTMANAGER = "alertmanager"
    DATADOG = "datadog"
    MANUAL = "manual"
    GENERIC_WEBHOOK = "generic_webhook"


class IncidentEventType(str, enum.Enum):
    """Classification of chronological incident timeline events."""

    ALERT = "alert"
    DEPLOYMENT = "deployment"
    LOG = "log"
    METRIC = "metric"
    CODE_CHANGE = "code_change"
    TIMELINE = "timeline"


class Incident(Base):
    """Production incident record."""

    __tablename__ = "incidents"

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
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(
        String(10), default=IncidentSeverity.P2.value, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(50), default=IncidentStatus.TRIGGERED.value, nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(
        String(50), default=IncidentSource.ALERTMANAGER.value, nullable=False, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    organization: Mapped["Organization"] = relationship("Organization", back_populates="incidents")
    service: Mapped["Service"] = relationship("Service", back_populates="incidents")
    events: Mapped[list["IncidentEvent"]] = relationship(
        "IncidentEvent",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentEvent.timestamp",
    )
    evidences: Mapped[list["Evidence"]] = relationship(
        "Evidence",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="Evidence.timestamp",
    )
    rcas: Mapped[list["IncidentRCA"]] = relationship(
        "IncidentRCA",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentRCA.created_at.desc()",
    )

    __table_args__ = (
        Index("ix_incidents_org_status", "org_id", "status"),
        Index("ix_incidents_org_created", "org_id", "created_at"),
    )


class IncidentEvent(Base):
    """Chronological timeline event associated with an incident."""

    __tablename__ = "incident_events"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(50), default=IncidentEventType.ALERT.value, nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False, index=True
    )

    # Relationships
    incident: Mapped["Incident"] = relationship("Incident", back_populates="events")

    __table_args__ = (Index("ix_incident_event_chronology", "incident_id", "timestamp"),)
