"""IncidentIQ API — SQLAlchemy Declarative Base.

All ORM models import from this module to share the same metadata instance.
This ensures Alembic can discover all models for migration generation.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models.

    Provides:
    - Shared metadata for Alembic migration discovery
    - Standard `id` (UUID primary key) and timestamp columns
    - `__repr__` for debugging
    """

    # All models inherit these common columns
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    def __repr__(self) -> str:
        class_name = type(self).__name__
        return f"<{class_name} id={self.id!s}>"
