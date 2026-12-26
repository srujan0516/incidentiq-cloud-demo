"""Master Product Schema Migration — Multi-Project Scope, Notifications, Feedback, Service Management.

Revision ID: 0005_master_product_schema
Revises: 0004_phase3_monitoring
Create Date: 2026-09-14 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_master_product_schema"
down_revision: str | None = "0004_phase3_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Add is_active to services
    op.add_column(
        "services",
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
    )

    # 2. Add project_id to engineering_knowledge
    op.add_column(
        "engineering_knowledge",
        sa.Column("project_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_engineering_knowledge_project_id",
        "engineering_knowledge",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_engineering_knowledge_project_id",
        "engineering_knowledge",
        ["project_id"],
        unique=False,
    )

    # 3. Create notification_recipients table
    op.create_table(
        "notification_recipients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "email", name="uq_project_recipient_email"),
    )
    op.create_index(
        "ix_notification_recipients_project",
        "notification_recipients",
        ["project_id"],
        unique=False,
    )

    # 4. Create notification_rules table
    op.create_table(
        "notification_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("recipient_ids", sa.JSON(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "event_type", name="uq_project_event_rule"),
    )
    op.create_index(
        "ix_notification_rules_project",
        "notification_rules",
        ["project_id"],
        unique=False,
    )

    # 5. Create customer_feedback table
    op.create_table(
        "customer_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=True),
        sa.Column("incident_id", sa.Uuid(), nullable=True),
        sa.Column("customer_email", sa.String(length=255), nullable=True),
        sa.Column("area", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=50), server_default="degraded", nullable=False),
        sa.Column("feedback_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), server_default="new", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_customer_feedback_project_status",
        "customer_feedback",
        ["project_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_customer_feedback_created_at",
        "customer_feedback",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("customer_feedback")
    op.drop_table("notification_rules")
    op.drop_table("notification_recipients")
    op.drop_index("ix_engineering_knowledge_project_id", table_name="engineering_knowledge")
    op.drop_constraint("fk_engineering_knowledge_project_id", "engineering_knowledge", type_="foreignkey")
    op.drop_column("engineering_knowledge", "project_id")
    op.drop_column("services", "is_active")
