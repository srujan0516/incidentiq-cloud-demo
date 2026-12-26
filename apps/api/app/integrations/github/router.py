"""GitHub Webhook API Router."""

import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import false, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org
from app.core.config import settings
from app.core.db.session import get_db
from app.core.models.integration import GitHubInstallation, WebhookDeliveryStatus, WebhookEvent
from app.core.models.organization import Organization
from app.core.models.project import Project, Repository
from app.core.models.pull_request import PullRequest
from app.integrations.github.pipeline import run_pr_analysis_pipeline
from app.integrations.github.webhook import (
    normalize_pr_payload,
    verify_github_signature,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/webhook",
    summary="GitHub App Webhook Endpoint",
    description="Receives GitHub webhooks, verifies HMAC signature, enforces delivery idempotency, and routes events.",
)
async def github_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    x_github_event: Annotated[str | None, Header(alias="X-GitHub-Event")] = None,
    x_github_delivery: Annotated[str | None, Header(alias="X-GitHub-Delivery")] = None,
    x_hub_signature_256: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
):
    """Process incoming GitHub webhook event with HMAC verification and deduplication."""
    # 1. Read raw body bytes for signature validation
    body_bytes = bytearray()
    async for chunk in request.stream():
        if len(body_bytes) + len(chunk) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Webhook payload exceeds 2 MiB")
        body_bytes.extend(chunk)

    # 2. Verify signature
    is_valid = verify_github_signature(body_bytes, x_hub_signature_256)
    if not is_valid:
        logger.warning(f"Invalid GitHub webhook signature. Delivery: {x_github_delivery}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Hub-Signature-256",
        )

    if not x_github_delivery or len(x_github_delivery) > 255:
        raise HTTPException(status_code=400, detail="Valid delivery ID required")
    delivery_id = x_github_delivery
    event_type = x_github_event or "unknown"

    # 3. Idempotency & Replay Protection Check
    existing_stmt = select(WebhookEvent).where(WebhookEvent.delivery_id == delivery_id)
    existing_res = await db.execute(existing_stmt)
    if existing_res.scalars().first():
        logger.info(f"Duplicate GitHub webhook delivery ignored: {delivery_id}")
        return {
            "status": "duplicate",
            "delivery_id": delivery_id,
            "message": "Event already received and processed",
        }

    # 4. Parse JSON payload
    try:
        payload = json.loads(body_bytes.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")

    # 5. Persist Webhook Event record
    webhook_event = WebhookEvent(
        delivery_id=delivery_id,
        source="github",
        event_type=event_type,
        signature_verified=True,
        payload=payload,
        status=WebhookDeliveryStatus.PROCESSING.value,
    )
    db.add(webhook_event)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        if await db.scalar(existing_stmt):
            return {"status": "duplicate", "delivery_id": delivery_id}
        raise

    # 6. Event Dispatching
    try:
        if event_type == "pull_request":
            pr_data = normalize_pr_payload(payload)
            action = pr_data["action"]

            # Repository names and unsigned query strings cannot establish ownership.
            # GitHub App events require a previously authorized installation.
            repo_stmt = (
                select(Repository)
                .join(Project)
                .where(
                    Repository.github_repo_id == pr_data["repo_id"],
                    Repository.full_name == pr_data["repo_full_name"],
                    Repository.is_active.is_(True),
                    Project.org_id == Repository.org_id,
                )
            )
            installation_id = pr_data["installation_id"]
            if installation_id:
                owner = (pr_data["repo_full_name"] or "").split("/", 1)[0]
                repo_stmt = repo_stmt.join(
                    GitHubInstallation, GitHubInstallation.org_id == Repository.org_id
                ).where(
                    GitHubInstallation.installation_id == installation_id,
                    GitHubInstallation.account_login == owner,
                    GitHubInstallation.is_active.is_(True),
                )
            elif not settings.is_development:
                repo_stmt = repo_stmt.where(false())
            matches = (await db.scalars(repo_stmt.limit(2))).all()
            if len(matches) != 1:
                webhook_event.status = WebhookDeliveryStatus.COMPLETED.value
                await db.commit()
                return {
                    "status": "ignored",
                    "delivery_id": delivery_id,
                    "message": "No unique authorized repository mapping",
                }
            repository = matches[0]

            # Upsert PullRequest
            pr_stmt = select(PullRequest).where(
                PullRequest.repository_id == repository.id,
                PullRequest.pr_number == pr_data["pr_number"],
            )
            pr_res = await db.execute(pr_stmt)
            pull_request = pr_res.scalars().first()

            if not pull_request:
                pull_request = PullRequest(
                    org_id=repository.org_id,
                    repository_id=repository.id,
                    pr_number=pr_data["pr_number"],
                    title=pr_data["title"],
                    author=pr_data["author"],
                    state=pr_data["state"],
                    head_sha=pr_data["head_sha"],
                    base_sha=pr_data["base_sha"],
                    head_branch=pr_data["head_branch"],
                    base_branch=pr_data["base_branch"],
                    html_url=pr_data["html_url"],
                )
                db.add(pull_request)
                await db.flush()
            else:
                # Update existing PR
                pull_request.title = pr_data["title"]
                pull_request.state = pr_data["state"]
                pull_request.head_sha = pr_data["head_sha"]
                pull_request.head_branch = pr_data["head_branch"]
                pull_request.base_branch = pr_data["base_branch"]
                if pr_data.get("merged"):
                    pull_request.state = "merged"

            await db.flush()

            # Trigger analysis pipeline if PR is opened or synchronized (updated)
            if action in ["opened", "synchronize", "reopened"]:
                await run_pr_analysis_pipeline(
                    db=db,
                    org_id=repository.org_id,
                    repository=repository,
                    pull_request=pull_request,
                    raw_payload=payload,
                )

        elif event_type == "installation":
            inst_data = payload.get("installation", {})
            inst_id = inst_data.get("id")
            account = inst_data.get("account", {})
            login = account.get("login", "unknown")
            action = payload.get("action", "created")

            installation = await db.scalar(
                select(GitHubInstallation).where(
                    GitHubInstallation.installation_id == inst_id,
                    GitHubInstallation.account_login == login,
                )
            )
            # Creating an installation does not confer ownership on any local tenant.
            if not installation:
                webhook_event.status = WebhookDeliveryStatus.COMPLETED.value
                await db.commit()
                return {
                    "status": "ignored",
                    "delivery_id": delivery_id,
                    "message": "Installation approval required",
                }
            if action in ("deleted", "suspend", "suspended"):
                installation.is_active = False
            elif action == "unsuspend":
                installation.is_active = True

        webhook_event.status = WebhookDeliveryStatus.COMPLETED.value
        await db.commit()

    except Exception as exc:
        # Roll back the receipt with the work so a legitimate redelivery can retry.
        await db.rollback()
        logger.error("Webhook processing failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Webhook processing failed")

    return {
        "status": "processed",
        "event": event_type,
        "delivery_id": delivery_id,
    }


@router.get(
    "/installations",
    summary="List connected GitHub App installations for tenant",
)
async def list_installations(
    current_org: Annotated[Organization, Depends(get_current_org)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    stmt = select(GitHubInstallation).where(
        GitHubInstallation.org_id == current_org.id,
        GitHubInstallation.is_active == True,
    )
    res = await db.execute(stmt)
    installations = res.scalars().all()
    return [
        {
            "id": inst.id,
            "installation_id": inst.installation_id,
            "account_login": inst.account_login,
            "account_type": inst.account_type,
            "is_active": inst.is_active,
            "created_at": inst.created_at,
        }
        for inst in installations
    ]
