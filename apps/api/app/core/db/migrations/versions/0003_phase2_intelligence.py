"""Phase 2 Intelligence Migration — Evidences, Incident RCAs, Engineering Knowledge, and PR Risk Factors.

Revision ID: 0003_phase2_intelligence
Revises: 0002_phase1_foundation
Create Date: 2026-09-13 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

# revision identifiers, used by Alembic.
revision: str = "0003_phase2_intelligence"
down_revision: str | None = "0002_phase1_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Ensure pgvector extension is present
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # 1. Update PR analyses with risk_factors and blast_radius
    op.add_column("pr_analyses", sa.Column("risk_factors", sa.JSON(), nullable=True))
    op.add_column("pr_analyses", sa.Column("blast_radius", sa.JSON(), nullable=True))

    # 2. Evidences Table
    op.create_table(
        "evidences",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "incident_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "deployment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("deployments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "service_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("services.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("evidence_type", sa.String(50), nullable=False, server_default="alert"),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("structured_data", sa.JSON(), nullable=True),
        sa.Column("reliability_score", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("embedding", Vector(384), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_evidence_org_incident", "evidences", ["org_id", "incident_id"])
    op.create_index(
        "ix_evidence_org_type_time", "evidences", ["org_id", "evidence_type", "timestamp"]
    )
    op.create_index("ix_evidence_org_service", "evidences", ["org_id", "service_id"])

    # 3. Incident RCAs Table
    op.create_table(
        "incident_rcas",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "incident_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(50), nullable=False, server_default="completed"),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("impact", sa.Text(), nullable=False),
        sa.Column("timeline_interpretation", sa.Text(), nullable=False),
        sa.Column("root_cause_candidates", sa.JSON(), nullable=True),
        sa.Column("probable_root_cause", sa.Text(), nullable=False),
        sa.Column("supporting_evidence_ids", sa.JSON(), nullable=True),
        sa.Column("contradicting_evidence_ids", sa.JSON(), nullable=True),
        sa.Column("affected_services", sa.JSON(), nullable=True),
        sa.Column(
            "related_deployment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("deployments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "related_pr_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("pull_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("confidence_factors", sa.JSON(), nullable=True),
        sa.Column("uncertainty_notes", sa.Text(), nullable=True),
        sa.Column("immediate_remediation", sa.JSON(), nullable=True),
        sa.Column("long_term_prevention", sa.JSON(), nullable=True),
        sa.Column("validation_steps", sa.JSON(), nullable=True),
        sa.Column("raw_llm_response", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_rca_org_incident", "incident_rcas", ["org_id", "incident_id"])
    op.create_index("ix_rca_incident_created", "incident_rcas", ["incident_id", "created_at"])

    # 4. Engineering Knowledge Table
    op.create_table(
        "engineering_knowledge",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "service_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("services.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "incident_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("category", sa.String(50), nullable=False, server_default="pattern"),
        sa.Column(
            "verification_status", sa.String(50), nullable=False, server_default="system_generated"
        ),
        sa.Column(
            "verified_by_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("embedding", Vector(384), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_knowledge_org_cat", "engineering_knowledge", ["org_id", "category"])
    op.create_index(
        "ix_knowledge_org_status", "engineering_knowledge", ["org_id", "verification_status"]
    )
    op.create_index(
        "ix_knowledge_org_service", "engineering_knowledge", ["org_id", "service_id"]
    )


def downgrade() -> None:
    op.drop_table("engineering_knowledge")
    op.drop_table("incident_rcas")
    op.drop_table("evidences")
    op.drop_column("pr_analyses", "blast_radius")
    op.drop_column("pr_analyses", "risk_factors")
