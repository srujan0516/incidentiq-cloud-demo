"""Repair fields previously only created by ORM, track alert episodes and mail delivery."""

import sqlalchemy as sa
from alembic import op

revision = "0006_schema_repair"
down_revision = "0005_master_product_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Some development installations already applied these columns manually.
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR(100)")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users(username)")
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS live_url VARCHAR(500)")
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS git_repo_url VARCHAR(500)")
    op.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS alert_email VARCHAR(255)")
    op.add_column("incidents", sa.Column("source_started_at", sa.DateTime(timezone=True)))
    op.create_index(
        "ix_incident_episode", "incidents", ["project_id", "source", "external_id", "created_at"]
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("recipient", sa.String(255), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("incident_id", sa.Uuid()),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_delivery_due", "notification_deliveries", ["state", "available_at"])


def downgrade() -> None:
    # Preserve user and project metadata that may predate this revision.
    op.drop_table("notification_deliveries")
    op.drop_index("ix_incident_episode", table_name="incidents")
    op.drop_column("incidents", "source_started_at")
