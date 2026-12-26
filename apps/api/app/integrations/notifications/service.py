"""High-level Notification Dispatch Service for IncidentIQ Events."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.models.incident import Incident
from app.core.models.notification import (
    NotificationDelivery,
    NotificationRecipient,
    NotificationRule,
)
from app.core.models.project import Project
from app.core.models.rca import IncidentRCA
from app.integrations.notifications.base import NotificationMessage
from app.integrations.notifications.email import EmailNotificationAdapter

logger = logging.getLogger(__name__)


class NotificationService:
    """Service to format and dispatch notifications across configured adapters."""

    def __init__(self, email_adapter: EmailNotificationAdapter | None = None):
        self.email_adapter = email_adapter or EmailNotificationAdapter()

    async def get_project_recipients(
        self,
        db: AsyncSession | None,
        project_id: uuid.UUID | None,
        event_type: str,
    ) -> list[str]:
        """Resolve recipient emails for a project event using configured rules."""
        if db is None:
            # Only allow the standalone adapter path for explicit non-production use.
            return [settings.NOTIFICATION_DEFAULT_RECIPIENT] if settings.is_development else []
        if not project_id:
            return []
        project = await db.get(Project, project_id)
        if project is None:
            return []
        rule = await db.scalar(
            select(NotificationRule).where(
                NotificationRule.org_id == project.org_id,
                NotificationRule.project_id == project_id,
                NotificationRule.event_type == event_type,
            )
        )
        if rule is None:
            return [project.alert_email] if project.alert_email else []
        if not rule.is_enabled:
            return []
        ids = []
        for value in rule.recipient_ids or []:
            try:
                ids.append(uuid.UUID(str(value)))
            except ValueError:
                continue
        return list(
            await db.scalars(
                select(NotificationRecipient.email).where(
                    NotificationRecipient.project_id == project_id,
                    NotificationRecipient.org_id == project.org_id,
                    NotificationRecipient.id.in_(ids),
                )
            )
        )

    async def _enqueue(
        self,
        db: AsyncSession | None,
        project_id: uuid.UUID | None,
        event_type: str,
        message: NotificationMessage,
    ) -> bool:
        if db is None:
            return await self.email_adapter.send(message) if settings.is_development else False
        if not project_id or not message.target_channel:
            return False
        key = (message.metadata or {}).get("incident_id")
        state = "queued"
        if not settings.NOTIFICATION_ENABLED:
            state = "disabled"
        elif self.email_adapter.dry_run:
            state = "dry_run"
        db.add(
            NotificationDelivery(
                project_id=project_id,
                event_type=event_type,
                state=state,
                recipient=message.target_channel,
                subject=" ".join(message.title.splitlines()),
                body=message.body,
                severity=message.severity,
                available_at=datetime.now(UTC),
                incident_id=uuid.UUID(key) if key else None,
            )
        )
        return state == "queued"

    async def notify_critical_incident(
        self,
        incident: Incident,
        service_name: str | None = None,
        recipient: str | None = None,
        db: AsyncSession | None = None,
    ) -> bool:
        """Trigger notification when a critical or high incident is detected or created."""
        target_service = service_name or "Unknown Service"
        recipients = (
            [recipient]
            if recipient
            else await self.get_project_recipients(
                db, incident.project_id, f"{incident.severity.lower()}_incident"
            )
        )

        success = bool(recipients)
        for target in recipients:
            msg = NotificationMessage(
                title=f"[IncidentIQ] {incident.severity.upper()} — {incident.title}",
                body=(
                    f"A new {incident.severity} incident has been opened for service '{target_service}'.\n\n"
                    f"• Incident ID: {incident.id}\n"
                    f"• Severity: {incident.severity}\n"
                    f"• Status: {incident.status.upper()}\n"
                    f"• Source: {incident.source}\n"
                    f"• Description: {incident.description or 'No details provided.'}\n\n"
                    f"Immediate investigation is recommended."
                ),
                severity=incident.severity,
                target_channel=target,
                metadata={
                    "incident_id": str(incident.id),
                    "severity": incident.severity,
                    "service": target_service,
                },
            )
            sent = await self._enqueue(
                db, incident.project_id, f"{incident.severity.lower()}_incident", msg
            )
            if not sent:
                success = False
        return success

    async def notify_high_risk_pr(
        self,
        pr_number: int,
        repo_name: str,
        title: str,
        risk_score: int,
        risk_level: str,
        risk_factors: list[dict[str, Any]] | None = None,
        recipient: str | None = None,
        project_id: uuid.UUID | None = None,
        db: AsyncSession | None = None,
    ) -> bool:
        """Trigger notification when a high-risk PR is analyzed."""
        factors_summary = ""
        if risk_factors:
            factors_summary = "\nKey Risk Factors:\n" + "\n".join(
                f"- {f.get('rule_id', 'Risk')}: {f.get('description', '')}"
                for f in risk_factors[:4]
            )

        recipients = (
            [recipient]
            if recipient
            else await self.get_project_recipients(db, project_id, "high_risk_pr")
        )
        success = bool(recipients)
        for target in recipients:
            msg = NotificationMessage(
                title=f"[IncidentIQ] High-Risk PR #{pr_number} in {repo_name}",
                body=(
                    f"Change Intelligence evaluated PR #{pr_number} ('{title}') with a high risk score of {risk_score}/100 ({risk_level.upper()}).\n"
                    f"{factors_summary}\n\n"
                    f"Carefully review blast radius and dependencies before approving or merging."
                ),
                severity="HIGH" if risk_level.lower() == "high" else "CRITICAL",
                target_channel=target,
                metadata={
                    "pr_number": pr_number,
                    "repo_name": repo_name,
                    "risk_score": risk_score,
                    "risk_level": risk_level,
                },
            )
            sent = await self._enqueue(db, project_id, "high_risk_pr", msg)
            if not sent:
                success = False
        return success

    async def notify_rca_completed(
        self,
        incident: Incident,
        rca: IncidentRCA,
        recipient: str | None = None,
        db: AsyncSession | None = None,
    ) -> bool:
        """Trigger notification when AI RAG Root Cause Analysis is completed."""
        remediation_text = ""
        if rca.immediate_remediation:
            remediation_text = "\nRecommended Immediate Remediation:\n" + "\n".join(
                f"1. {step}" for step in rca.immediate_remediation[:3]
            )

        recipients = (
            [recipient]
            if recipient
            else await self.get_project_recipients(db, incident.project_id, "rca_completed")
        )
        success = bool(recipients)
        for target in recipients:
            msg = NotificationMessage(
                title=f"[IncidentIQ] RCA Completed: {incident.title}",
                body=(
                    f"AI Root Cause Analysis completed with {int(rca.confidence_score * 100)}% confidence.\n\n"
                    f"Probable Root Cause:\n{rca.probable_root_cause}\n"
                    f"{remediation_text}\n\n"
                    f"Impact Summary:\n{rca.impact}"
                ),
                severity=incident.severity,
                target_channel=target,
                metadata={
                    "incident_id": str(incident.id),
                    "rca_id": str(rca.id),
                    "confidence": rca.confidence_score,
                },
            )
            sent = await self._enqueue(db, incident.project_id, "rca_completed", msg)
            if not sent:
                success = False
        return success

    async def notify_incident_resolved(
        self,
        incident: Incident,
        recipient: str | None = None,
        service_name: str | None = None,
        db: AsyncSession | None = None,
    ) -> bool:
        """Trigger notification when an incident is marked resolved."""
        recipients = (
            [recipient]
            if recipient
            else await self.get_project_recipients(db, incident.project_id, "incident_recovered")
        )
        success = bool(recipients)
        target_service = service_name or "Service"
        for target in recipients:
            msg = NotificationMessage(
                title=f"[IncidentIQ] Resolved — {target_service}",
                body=(
                    f"The incident has recovered and been marked as RESOLVED.\n\n"
                    f"• Service: {target_service}\n"
                    f"• Incident: {incident.title} (ID: {incident.id})\n"
                    f"• Severity: {incident.severity}\n"
                    f"• Status: RESOLVED\n\n"
                    f"Review the incident timeline in IncidentIQ."
                ),
                severity="RESOLVED",
                target_channel=target,
                metadata={"incident_id": str(incident.id)},
            )
            sent = await self._enqueue(db, incident.project_id, "incident_recovered", msg)
            if not sent:
                success = False
        return success

    async def send_test_email(self, recipient: str | None = None) -> bool:
        """Send a test email to verify SMTP configuration."""
        target = recipient or settings.NOTIFICATION_DEFAULT_RECIPIENT
        msg = NotificationMessage(
            title="IncidentIQ SMTP Verification",
            body=(
                "This is a test notification from IncidentIQ.\n\n"
                "If you are seeing this message, your SMTP configuration (or local Mailpit server) "
                "is operating properly."
            ),
            severity="INFO",
            target_channel=target,
        )
        return await self.email_adapter.send(msg)


# Global singleton instance
notification_service = NotificationService()
