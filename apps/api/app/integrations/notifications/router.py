import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import (
    get_current_org,
    get_current_user,
    require_current_project,
    require_role,
)
from app.core.config import settings
from app.core.db.session import get_db
from app.core.models.notification import (
    NotificationDelivery,
    NotificationEventType,
    NotificationRecipient,
    NotificationRule,
)
from app.core.models.organization import Organization, OrganizationMember, Role, User
from app.core.models.project import Project
from app.integrations.notifications.service import notification_service

router = APIRouter()


class TestEmailRequest(BaseModel):
    recipient: EmailStr | None = None


class NotificationConfigResponse(BaseModel):
    smtp_host: str | None
    smtp_port: int
    smtp_tls: bool
    smtp_from: str
    notification_enabled: bool
    default_recipient: str
    dry_run: bool


class TestEmailResponse(BaseModel):
    success: bool
    recipient: str
    message: str


class RecipientCreate(BaseModel):
    name: str = Field(..., max_length=255)
    email: EmailStr = Field(..., max_length=255)
    project_id: uuid.UUID | None = None


class RecipientResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    email: str


class RuleUpdate(BaseModel):
    event_type: NotificationEventType
    recipient_ids: list[str] = Field(default_factory=list)
    is_enabled: bool = True


class RuleResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    event_type: str
    recipient_ids: list[str]
    is_enabled: bool


@router.get(
    "/config",
    response_model=NotificationConfigResponse,
    summary="Get current notification and SMTP configuration",
)
async def get_notification_config(
    _org: Annotated[Organization, Depends(get_current_org)],
    _user: Annotated[User, Depends(get_current_user)],
):
    """Retrieve current SMTP and notification settings (safe, passwords hidden)."""
    return NotificationConfigResponse(
        smtp_host=settings.SMTP_HOST,
        smtp_port=settings.SMTP_PORT,
        smtp_tls=settings.SMTP_TLS,
        smtp_from=settings.SMTP_FROM,
        notification_enabled=settings.NOTIFICATION_ENABLED,
        default_recipient=settings.NOTIFICATION_DEFAULT_RECIPIENT,
        dry_run=notification_service.email_adapter.dry_run,
    )


@router.post(
    "/test",
    response_model=TestEmailResponse,
    summary="Send a test notification email",
)
async def send_test_notification(
    payload: TestEmailRequest,
    _org: Annotated[Organization, Depends(get_current_org)],
    _user: Annotated[User, Depends(get_current_user)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Send an immediate test notification to verify SMTP or Mailpit connectivity."""
    target = payload.recipient or settings.NOTIFICATION_DEFAULT_RECIPIENT
    if not settings.NOTIFICATION_ENABLED or notification_service.email_adapter.dry_run:
        mode = "disabled" if not settings.NOTIFICATION_ENABLED else "in dry run mode"
        return TestEmailResponse(
            success=False, recipient=target, message=f"Notifications are {mode}. No email was sent."
        )
    success = await notification_service.send_test_email(recipient=target)

    if not success:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to deliver test email to {target}. Check SMTP host and connectivity.",
        )

    return TestEmailResponse(
        success=True,
        recipient=target,
        message=f"SMTP relay accepted the test message for {target}",
    )


# ---------------------------------------------------------------------------
# Project-Level Notification Recipients & Rules
# ---------------------------------------------------------------------------
@router.get(
    "/recipients",
    response_model=list[RecipientResponse],
    summary="List notification recipients for active project",
)
async def list_recipients(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """List up to 3 notification recipients configured for the selected project."""
    stmt = select(NotificationRecipient).where(
        NotificationRecipient.org_id == current_org.id,
        NotificationRecipient.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    recipients = res.scalars().all()
    return [
        RecipientResponse(
            id=r.id,
            project_id=r.project_id,
            name=r.name,
            email=r.email,
        )
        for r in recipients
    ]


@router.post(
    "/recipients",
    response_model=RecipientResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a notification recipient for project (max 3)",
)
async def add_recipient(
    payload: RecipientCreate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Add a new recipient to the project. Maximum of 3 allowed per project."""
    # Validate project belongs to current org
    p_stmt = select(Project).where(
        Project.id == current_project.id, Project.org_id == current_org.id
    )
    p_res = await db.execute(p_stmt)
    if not p_res.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in active organization",
        )

    # Enforce limit of 3 recipients per project
    count_stmt = select(NotificationRecipient).where(
        NotificationRecipient.project_id == current_project.id
    )
    count_res = await db.execute(count_stmt)
    existing = count_res.scalars().all()
    if len(existing) >= 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum of 3 notification recipients reached for this project",
        )

    recipient = NotificationRecipient(
        org_id=current_org.id,
        project_id=current_project.id,
        name=payload.name,
        email=payload.email,
    )
    db.add(recipient)
    await db.commit()
    await db.refresh(recipient)

    return RecipientResponse(
        id=recipient.id,
        project_id=recipient.project_id,
        name=recipient.name,
        email=recipient.email,
    )


@router.delete(
    "/recipients/{recipient_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a notification recipient",
)
async def delete_recipient(
    recipient_id: uuid.UUID,
    current_project: Annotated[Project, Depends(require_current_project)],
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    """Delete a notification recipient."""
    stmt = select(NotificationRecipient).where(
        NotificationRecipient.id == recipient_id,
        NotificationRecipient.project_id == current_project.id,
        NotificationRecipient.org_id == current_org.id,
    )
    res = await db.execute(stmt)
    r = res.scalars().first()
    if not r:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recipient not found in active organization",
        )

    await db.delete(r)
    await db.commit()


@router.get(
    "/rules",
    response_model=list[RuleResponse],
    summary="List notification routing rules for project",
)
async def list_rules(
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """List configured event rules for the selected project."""
    stmt = select(NotificationRule).where(
        NotificationRule.org_id == current_org.id,
        NotificationRule.project_id == current_project.id,
    )
    res = await db.execute(stmt)
    rules = res.scalars().all()
    return [
        RuleResponse(
            id=r.id,
            project_id=r.project_id,
            event_type=r.event_type,
            recipient_ids=r.recipient_ids or [],
            is_enabled=r.is_enabled,
        )
        for r in rules
    ]


@router.put(
    "/rules",
    response_model=RuleResponse,
    summary="Create or update an event routing rule for project",
)
async def upsert_rule(
    payload: RuleUpdate,
    current_org: Annotated[Organization, Depends(get_current_org)],
    current_project: Annotated[Project, Depends(require_current_project)],
    _role: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Create or update a routing rule mapping an event to selected recipients."""
    recipients = await db.scalars(
        select(NotificationRecipient.id).where(
            NotificationRecipient.org_id == current_org.id,
            NotificationRecipient.project_id == current_project.id,
        )
    )
    if set(payload.recipient_ids) - {str(rid) for rid in recipients}:
        raise HTTPException(status_code=422, detail="Unknown project recipient")
    stmt = select(NotificationRule).where(
        NotificationRule.org_id == current_org.id,
        NotificationRule.project_id == current_project.id,
        NotificationRule.event_type == payload.event_type,
    )
    res = await db.execute(stmt)
    rule = res.scalars().first()

    if rule:
        rule.recipient_ids = payload.recipient_ids
        rule.is_enabled = payload.is_enabled
    else:
        rule = NotificationRule(
            org_id=current_org.id,
            project_id=current_project.id,
            event_type=payload.event_type,
            recipient_ids=payload.recipient_ids,
            is_enabled=payload.is_enabled,
        )
        db.add(rule)

    await db.commit()
    await db.refresh(rule)

    return RuleResponse(
        id=rule.id,
        project_id=rule.project_id,
        event_type=rule.event_type,
        recipient_ids=rule.recipient_ids or [],
        is_enabled=rule.is_enabled,
    )


@router.get("/deliveries")
async def list_deliveries(
    current_project: Annotated[Project, Depends(require_current_project)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Project dispatch history without private addresses or message bodies."""
    rows = await db.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.project_id == current_project.id)
        .order_by(NotificationDelivery.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": row.id,
            "incident_id": row.incident_id,
            "event_type": row.event_type,
            "state": row.state,
            "attempts": row.attempts,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]
