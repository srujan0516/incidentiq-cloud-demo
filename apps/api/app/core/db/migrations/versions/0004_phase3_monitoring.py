"""Phase 3 Monitoring Migration — Service Health Checks and URL configuration.

Revision ID: 0004_phase3_monitoring
Revises: 0003_phase2_intelligence
Create Date: 2026-09-14 01:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_phase3_monitoring"
down_revision: str | None = "0003_phase2_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Add health check configuration to services table
    op.add_column("services", sa.Column("health_check_url", sa.String(length=500), nullable=True))
    op.add_column(
        "services",
        sa.Column("check_interval_seconds", sa.Integer(), server_default="30", nullable=False),
    )

    # 2. Create service_health_checks table
    op.create_table(
        "service_health_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("is_healthy", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_service_health_checks_org_id",
        "service_health_checks",
        ["org_id"],
        unique=False,
    )
    op.create_index(
        "ix_service_health_checks_service_id",
        "service_health_checks",
        ["service_id"],
        unique=False,
    )
    op.create_index(
        "ix_service_health_checks_checked_at",
        "service_health_checks",
        ["checked_at"],
        unique=False,
    )
    op.create_index(
        "ix_service_health_checks_service_checked",
        "service_health_checks",
        ["service_id", "checked_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_service_health_checks_service_checked", table_name="service_health_checks")
    op.drop_index("ix_service_health_checks_checked_at", table_name="service_health_checks")
    op.drop_index("ix_service_health_checks_service_id", table_name="service_health_checks")
    op.drop_index("ix_service_health_checks_org_id", table_name="service_health_checks")
    op.drop_table("service_health_checks")
    op.drop_column("services", "check_interval_seconds")
    op.drop_column("services", "health_check_url")
