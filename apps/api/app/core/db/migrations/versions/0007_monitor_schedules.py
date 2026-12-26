"""Durable probe leases and distinct manual, scheduled and legacy check history."""

import sqlalchemy as sa
from alembic import op

revision = "0007_monitor_schedules"
down_revision = "0006_schema_repair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "monitor_schedules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "service_id",
            sa.Uuid(),
            sa.ForeignKey("services.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("config_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_monitor_schedules_next_check_at", "monitor_schedules", ["next_check_at"])
    table = "service_health_checks"
    # Old rows combined user-triggered checks and timers. Keep them out of availability.
    op.add_column(
        table, sa.Column("source", sa.String(12), server_default="legacy", nullable=False)
    )
    op.alter_column(table, "source", server_default=None)
    op.add_column(table, sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True))
    op.add_column(table, sa.Column("config_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("uq_service_check_slot", table, ["service_id", "scheduled_for"])


def downgrade() -> None:
    table = "service_health_checks"
    op.drop_constraint("uq_service_check_slot", table, type_="unique")
    op.drop_column(table, "config_updated_at")
    op.drop_column(table, "scheduled_for")
    op.drop_column(table, "source")
    op.drop_table("monitor_schedules")
