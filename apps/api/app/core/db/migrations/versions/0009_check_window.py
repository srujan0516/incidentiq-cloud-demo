"""Cover the monitoring window without blocking ongoing probe writes."""

from alembic import op

revision = "0009_check_window"
down_revision = "0008_code_reviews"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_checks_window",
            "service_health_checks",
            ["org_id", "service_id", "source", "checked_at"],
            postgresql_include=["config_updated_at", "is_healthy", "latency_ms", "scheduled_for"],
            postgresql_concurrently=True,
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_checks_window", table_name="service_health_checks", postgresql_concurrently=True
        )
