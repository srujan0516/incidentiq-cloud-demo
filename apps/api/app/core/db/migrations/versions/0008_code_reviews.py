"""Project-scoped review snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0008_code_reviews"
down_revision = "0007_monitor_schedules"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "code_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_code_review_project_created", "code_reviews", ["project_id", "created_at"])


def downgrade():
    op.drop_table("code_reviews")
