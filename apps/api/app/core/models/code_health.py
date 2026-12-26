"""Retain two bounded review snapshots per project."""

import uuid

from sqlalchemy import JSON, ForeignKey, Index, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import Base


class CodeReview(Base):
    __tablename__ = "code_reviews"
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("projects.id", ondelete="CASCADE")
    )
    result: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (Index("ix_code_review_project_created", "project_id", "created_at"),)
