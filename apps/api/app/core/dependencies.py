"""IncidentIQ API — FastAPI Dependencies.

Shared FastAPI dependency functions injected into route handlers.
Follows the pattern: each dependency is a function that FastAPI calls
and injects the result into the route handler parameter.
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.session import get_async_db

# ---------------------------------------------------------------------------
# Database Session Dependency
# ---------------------------------------------------------------------------
# Usage in routes:
#   async def my_route(db: DbSession):
#       result = await db.execute(...)
# ---------------------------------------------------------------------------
DbSession = Annotated[AsyncSession, Depends(get_async_db)]

# ---------------------------------------------------------------------------
# Future dependencies (added in later phases):
# ---------------------------------------------------------------------------
# CurrentUser — extracted from JWT token (Phase 3)
# TenantContext — org_id + project_ids from JWT (Phase 3)
# RateLimiter — per-user rate limiting (Phase 15)
# ---------------------------------------------------------------------------
