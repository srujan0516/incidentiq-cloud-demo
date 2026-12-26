"""Service Health Check and Synthetic Monitoring Domain Model."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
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
    from app.core.models.project import Service


class MonitorSchedule(Base):
    """One durable cursor and short-lived probe lease per service."""

    __tablename__ = "monitor_schedules"

    service_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("services.id", ondelete="CASCADE"), unique=True
    )
    config_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid())
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ServiceHealthCheck(Base):
    """Historical record of an automated or manual synthetic health probe."""

    __tablename__ = "service_health_checks"

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_healthy: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    source: Mapped[str] = mapped_column(String(12), default="scheduled")
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Relationships
    service: Mapped["Service"] = relationship("Service", foreign_keys=[service_id])

    __table_args__ = (
        Index("ix_service_health_checks_service_checked", "service_id", "checked_at"),
        Index(
            "ix_checks_window",
            "org_id",
            "service_id",
            "source",
            "checked_at",
            postgresql_include=["config_updated_at", "is_healthy", "latency_ms", "scheduled_for"],
        ).ddl_if(dialect="postgresql"),
        UniqueConstraint("service_id", "scheduled_for", name="uq_service_check_slot"),
    )
