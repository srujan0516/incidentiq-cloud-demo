"""Serialize each project batch and persist transitions, evidence and delivery intents together."""

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models.evidence import Evidence
from app.core.models.incident import Incident, IncidentEvent
from app.core.models.project import Project, Service
from app.integrations.ingestion.adapters.base import NormalizedAlert
from app.integrations.notifications.service import notification_service


async def process_normalized_alerts(
    db: AsyncSession,
    org_id: uuid.UUID,
    alerts: list[NormalizedAlert],
    project_id: uuid.UUID,
) -> list[Incident]:
    project = await db.scalar(
        select(Project).where(Project.id == project_id, Project.org_id == org_id).with_for_update()
    )
    if not project:
        raise HTTPException(404, "Unknown project")

    processed = []
    for alert in alerts:
        identity = alert.external_id or alert.correlation_id
        if (
            not isinstance(alert.title, str)
            or not 0 < len(alert.title) <= 475
            or (identity and len(identity) > 255)
        ):
            raise HTTPException(422, "Invalid alert title or identifier")
        incident = None
        if identity:
            field = Incident.external_id if alert.external_id else Incident.correlation_id
            incident = await db.scalar(
                select(Incident)
                .where(
                    Incident.org_id == org_id,
                    Incident.project_id == project_id,
                    Incident.source == alert.source,
                    field == identity,
                )
                .order_by(Incident.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        prior = incident.source_started_at if incident else None
        if prior and prior.tzinfo is None:
            prior = prior.replace(tzinfo=UTC)
        if prior and alert.started_at and alert.started_at < prior:
            continue
        if incident and incident.status == "resolved":
            if alert.resolved or (prior and alert.started_at and alert.started_at <= prior):
                continue
            incident = None

        if alert.resolved:
            if not incident or (prior and alert.started_at != prior):
                continue
            incident.status = "resolved"
            incident.resolved_at = alert.timestamp
            await notification_service.notify_incident_resolved(
                incident, service_name=alert.service_name, db=db
            )
            label = "Recovered"
        elif incident:
            if alert.started_at:
                incident.source_started_at = alert.started_at
            if alert.severity < incident.severity:
                incident.severity = alert.severity
                await notification_service.notify_critical_incident(
                    incident, alert.service_name, db=db
                )
                label = "Escalated"
            else:
                processed.append(incident)
                continue
        else:
            service_id = None
            if alert.service_name:
                service_id = await db.scalar(
                    select(Service.id).where(
                        Service.org_id == org_id,
                        Service.project_id == project_id,
                        (Service.slug == alert.service_name.lower())
                        | (Service.name == alert.service_name),
                    )
                )
            incident = Incident(
                org_id=org_id,
                project_id=project_id,
                service_id=service_id,
                title=alert.title,
                description=alert.description,
                severity=alert.severity,
                status="triggered",
                source=alert.source,
                external_id=alert.external_id,
                correlation_id=(alert.correlation_id or "")[:255] or None,
                source_started_at=alert.started_at,
                created_at=datetime.now(UTC),
            )
            db.add(incident)
            await db.flush()
            await notification_service.notify_critical_incident(incident, alert.service_name, db=db)
            label = "Opened"

        title = f"{label} · {alert.title}"
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="alert",
                source=alert.source,
                title=title,
                description=alert.description,
                payload=alert.raw_payload,
                timestamp=alert.timestamp,
            )
        )
        db.add(
            Evidence(
                org_id=org_id,
                incident_id=incident.id,
                service_id=incident.service_id,
                evidence_type="alert",
                source=alert.source,
                title=title,
                content=f"{title}\n{alert.description or ''}",
                structured_data=alert.raw_payload,
                reliability_score=0.90,
                timestamp=alert.timestamp,
            )
        )
        await db.flush()
        processed.append(incident)
    await db.commit()
    return processed
