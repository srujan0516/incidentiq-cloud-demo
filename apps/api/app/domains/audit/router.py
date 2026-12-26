"""Audit Log API Router."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_role
from app.core.db.session import get_db
from app.core.models.audit import AuditLog
from app.core.models.organization import Organization, OrganizationMember, Role

router = APIRouter()


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    details: dict[str, Any] | None
    ip_address: str | None
    created_at: datetime


@router.get(
    "",
    response_model=list[AuditLogResponse],
    summary="List security and compliance audit logs (Admin only)",
)
async def list_audit_logs(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ADMIN))],
    action: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(le=200)] = 100,
):
    """Retrieve immutable audit log records for the active organization."""
    query = (
        select(AuditLog)
        .where(AuditLog.org_id == current_org.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )

    if action:
        query = query.where(AuditLog.action == action)

    res = await db.execute(query)
    records = res.scalars().all()

    return [
        AuditLogResponse(
            id=r.id,
            org_id=r.org_id,
            user_id=r.user_id,
            action=r.action,
            resource_type=r.resource_type,
            resource_id=r.resource_id,
            details=r.details,
            ip_address=r.ip_address,
            created_at=r.created_at,
        )
        for r in records
    ]
