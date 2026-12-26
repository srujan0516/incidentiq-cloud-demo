"""Initial Alembic migration — Phase 1 Foundation.

This migration is intentionally empty.
It establishes the migration baseline.
Domain model tables are added in Phase 2.
"""
from alembic import op

# Migration metadata
revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Phase 1: No tables yet. Tables added in Phase 2 (domain model)."""
    # Verify that pgvector extension is available
    # (installed via infra/postgres/init.sql at container creation)
    op.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")


def downgrade() -> None:
    """Downgrade: nothing to remove."""
    pass
