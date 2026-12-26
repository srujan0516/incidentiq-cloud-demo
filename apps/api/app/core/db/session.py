"""IncidentIQ API — SQLAlchemy Database Session Management."""

from collections.abc import AsyncGenerator

from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings


def _pool_options(url: str) -> dict[str, int]:
    # SQLite test databases may use NullPool or StaticPool, neither accepts queue limits.
    if url.startswith("sqlite"):
        return {}
    return {
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_timeout": settings.DB_POOL_TIMEOUT,
    }


# ---------------------------------------------------------------------------
# Async engine (used by FastAPI async route handlers)
# ---------------------------------------------------------------------------
async_engine = create_async_engine(
    str(settings.DATABASE_ASYNC_URL),
    **_pool_options(str(settings.DATABASE_ASYNC_URL)),
    pool_pre_ping=True,  # Detect stale connections
    echo=settings.is_development,  # Log SQL in development
)

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,  # Objects remain usable after commit
    autocommit=False,
    autoflush=False,
)

# ---------------------------------------------------------------------------
# Sync engine (used by Alembic migrations and occasional sync operations)
# ---------------------------------------------------------------------------
sync_engine = create_engine(
    str(settings.DATABASE_URL),
    **_pool_options(str(settings.DATABASE_URL)),
    pool_pre_ping=True,
    echo=settings.is_development,
)

SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    autocommit=False,
    autoflush=False,
)


# ---------------------------------------------------------------------------
# FastAPI dependency — provides async DB session to route handlers
# ---------------------------------------------------------------------------
async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that provides an async database session.

    Usage:
        @router.get("/example")
        async def my_route(db: AsyncSession = Depends(get_async_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# Alias for convenience
get_db = get_async_db


# ---------------------------------------------------------------------------
# Health check utility
# ---------------------------------------------------------------------------
async def check_db_connection() -> bool:
    """Verify database connectivity. Used by /health/ready endpoint."""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
