"""Bounded HTTP probes and deterministic incident transitions."""

import asyncio
import ipaddress
import socket
import ssl
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.models.evidence import Evidence, EvidenceType
from app.core.models.incident import (
    Incident,
    IncidentEvent,
    IncidentEventType,
    IncidentSeverity,
    IncidentStatus,
)
from app.core.models.monitoring import ServiceHealthCheck
from app.core.models.project import Service
from app.integrations.notifications.service import notification_service

CONSECUTIVE_FAILURES_FOR_P1 = 3
CONSECUTIVE_SLOW_FOR_P2 = 5
CONSECUTIVE_NORMAL_FOR_RECOVERY = 2
HIGH_LATENCY_THRESHOLD_MS = 2000.0
PROBE_TIMEOUT_SECONDS = 5.0
SOURCE = "synthetic_prober"
ProbeResult = tuple[bool, int | None, float, str | None]
_TLS = ssl.create_default_context()


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive timestamps. PostgreSQL returns timezone-aware values.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def interval_seconds(service: Service) -> int:
    return max(5, min(service.check_interval_seconds or 30, 86400))


def same_streak(newer: datetime, older: datetime, interval: int) -> bool:
    """A missed scheduled slot breaks both alert and dashboard streaks."""
    gap = as_utc(newer) - as_utc(older)
    return timedelta(0) < gap <= timedelta(seconds=interval * 1.5)


def parse_target(url: str) -> httpx.URL:
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise ValueError("Invalid HTTP(S) target") from exc
    if (
        target.scheme not in ("http", "https")
        or not target.host
        or target.userinfo
        or "%" in target.host
    ):
        raise ValueError("A valid HTTP(S) URL without credentials is required")
    return target


async def _probe_target(url: str) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
    target = parse_target(url)
    if settings.is_development:
        return target, {}, {}

    # Check every answer, then connect to a vetted numeric address. Keep the
    # original TLS identity and HTTP authority without performing a second lookup.
    hostname = target.raw_host.decode("ascii")
    answers = await asyncio.get_running_loop().getaddrinfo(
        hostname,
        target.port or (443 if target.scheme == "https" else 80),
        type=socket.SOCK_STREAM,
    )
    addresses = [ipaddress.ip_address(answer[4][0]) for answer in answers]
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        for ip in addresses
    ):
        raise ValueError("This worker allows only public HTTP(S) targets")
    return (
        target.copy_with(host=str(addresses[0])),
        {"Host": target.netloc.decode("ascii")},
        {"sni_hostname": hostname},
    )


class SyntheticProber:
    def __init__(self, timeout: float = PROBE_TIMEOUT_SECONDS):
        self.timeout = timeout

    async def probe_url(self, url: str, timeout: float | None = None) -> ProbeResult:
        """Time to response headers, with one deadline spanning DNS, TCP, TLS and HTTP."""
        deadline = self.timeout if timeout is None else timeout
        start = time.perf_counter()
        status = None
        error = None
        try:
            async with asyncio.timeout(deadline):
                target, headers, extensions = await _probe_target(url)
                async with httpx.AsyncClient(
                    timeout=deadline,
                    follow_redirects=False,
                    trust_env=False,
                    verify=_TLS,
                ) as client:
                    # Stop at response headers. Never buffer a remote body in the monitor.
                    async with client.stream(
                        "GET", target, headers=headers, extensions=extensions
                    ) as response:
                        status = response.status_code
                        if not 200 <= status < 300:
                            error = f"Unhealthy status code: {status}"
        except (TimeoutError, httpx.TimeoutException):
            error = f"Health probe timed out after {deadline}s"
        except ValueError:
            error = "Target rejected by HTTP probe policy"
        except (OSError, httpx.HTTPError, httpx.InvalidURL) as exc:
            # Raw transport messages can contain URLs and credentials.
            error = f"Connection error: {type(exc).__name__}"
        return error is None, status, round((time.perf_counter() - start) * 1000, 2), error

    async def probe_service(
        self,
        db: AsyncSession,
        service: Service,
        timeout: float | None = None,
        *,
        source: Literal["scheduled", "manual"] = "scheduled",
    ) -> ServiceHealthCheck | None:
        """Immediate checks. The worker calls record_result after validating its lease."""
        if not service.health_check_url:
            return None
        result = await self.probe_url(service.health_check_url, timeout)
        check = await self.record_result(db, service, result, source=source)
        await db.commit()
        return check

    async def record_result(
        self,
        db: AsyncSession,
        service: Service,
        result: ProbeResult,
        *,
        scheduled_for: datetime | None = None,
        source: Literal["scheduled", "manual"] = "scheduled",
    ) -> ServiceHealthCheck:
        """Write telemetry and any transition and alert intent in the caller's transaction."""
        healthy, status, latency, error = result
        now = datetime.now(UTC)
        check = ServiceHealthCheck(
            org_id=service.org_id,
            service_id=service.id,
            source=source,
            scheduled_for=(scheduled_for or now) if source == "scheduled" else None,
            config_updated_at=service.updated_at,
            status_code=status,
            latency_ms=latency,
            is_healthy=healthy,
            error_message=error,
            checked_at=now,
        )
        db.add(check)
        await db.flush()
        if source == "scheduled":
            await self._evaluate_detection_rules(db, service, check)
        return check

    async def _evaluate_detection_rules(
        self,
        db: AsyncSession,
        service: Service,
        latest: ServiceHealthCheck,
    ) -> None:
        active_query = (
            select(Incident)
            .where(
                Incident.service_id == service.id,
                Incident.org_id == service.org_id,
                Incident.project_id == service.project_id,
                Incident.status != IncidentStatus.RESOLVED.value,
                Incident.source == SOURCE,
            )
            .order_by(Incident.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        # A normal sample can only close an existing incident. Store it for
        # future streaks, but skip loading probe history if there is none to close.
        normal = latest.is_healthy and latest.latency_ms < HIGH_LATENCY_THRESHOLD_MS
        active = await db.scalar(active_query) if normal else None
        if normal and active is None:
            return

        previous = (
            await db.scalars(
                select(ServiceHealthCheck)
                .where(
                    ServiceHealthCheck.org_id == service.org_id,
                    ServiceHealthCheck.service_id == service.id,
                    ServiceHealthCheck.config_updated_at == service.updated_at,
                    ServiceHealthCheck.source == "scheduled",
                    ServiceHealthCheck.id != latest.id,
                )
                .order_by(ServiceHealthCheck.checked_at.desc())
                .limit(CONSECUTIVE_SLOW_FOR_P2 - 1)
            )
        ).all()
        checks = [latest]
        for prior in previous:
            # A missing slot breaks a consecutive streak, including recovery.
            current_slot = checks[-1].scheduled_for or checks[-1].checked_at
            prior_slot = prior.scheduled_for or prior.checked_at
            if not same_streak(current_slot, prior_slot, interval_seconds(service)):
                break
            checks.append(prior)

        outage = len(checks) >= CONSECUTIVE_FAILURES_FOR_P1 and all(
            not c.is_healthy for c in checks[:CONSECUTIVE_FAILURES_FOR_P1]
        )
        slow = len(checks) >= CONSECUTIVE_SLOW_FOR_P2 and all(
            c.is_healthy and c.latency_ms >= HIGH_LATENCY_THRESHOLD_MS for c in checks
        )
        recovered = len(checks) >= CONSECUTIVE_NORMAL_FOR_RECOVERY and all(
            c.is_healthy and c.latency_ms < HIGH_LATENCY_THRESHOLD_MS
            for c in checks[:CONSECUTIVE_NORMAL_FOR_RECOVERY]
        )
        if not (outage or slow or recovered):
            return
        if recovered:
            assert active is not None
            active.status = IncidentStatus.RESOLVED.value
            active.resolved_at = latest.checked_at
            db.add(
                IncidentEvent(
                    incident_id=active.id,
                    event_type=IncidentEventType.TIMELINE.value,
                    source=SOURCE,
                    title=f"Health probe recovered: {service.name}",
                    description=f"Two normal checks. Latest HTTP {latest.status_code}, {latest.latency_ms:.1f} ms.",
                    timestamp=latest.checked_at,
                )
            )
            await notification_service.notify_incident_resolved(
                incident=active,
                service_name=service.name,
                db=db,
            )
            return

        active = await db.scalar(active_query)
        severity = IncidentSeverity.P1.value if outage else IncidentSeverity.P2.value
        if active and (not outage or active.severity == severity):
            # Raw samples retain continuing failures. Avoid flooding the timeline.
            return
        title = (
            f"Health Probe Failing on {service.name}"
            if outage
            else f"High Latency Detected on {service.name}"
        )
        detail = (
            f"{CONSECUTIVE_FAILURES_FOR_P1} consecutive failures. Latest: {latest.error_message or latest.status_code}."
            if outage
            else f"{CONSECUTIVE_SLOW_FOR_P2} successful checks at or above {HIGH_LATENCY_THRESHOLD_MS:g} ms. "
            f"Latest: {latest.latency_ms:.1f} ms."
        )
        if active:
            active.title = title
            active.description = detail
            active.severity = severity
            event_title = f"Escalated to P1: {title}"
        else:
            active = Incident(
                org_id=service.org_id,
                project_id=service.project_id,
                service_id=service.id,
                title=title,
                description=detail,
                severity=severity,
                status=IncidentStatus.TRIGGERED.value,
                source=SOURCE,
                created_at=latest.checked_at,
                source_started_at=checks[2 if outage else 4].checked_at,
            )
            db.add(active)
            await db.flush()
            event_title = title

        db.add(
            IncidentEvent(
                incident_id=active.id,
                event_type=IncidentEventType.ALERT.value,
                source=SOURCE,
                title=event_title,
                description=detail,
                timestamp=latest.checked_at,
            )
        )
        db.add(
            Evidence(
                org_id=service.org_id,
                incident_id=active.id,
                service_id=service.id,
                evidence_type=EvidenceType.ALERT.value if outage else EvidenceType.METRIC.value,
                source=SOURCE,
                title=event_title,
                content=detail,
                structured_data={"check_ids": [str(c.id) for c in checks[: 3 if outage else 5]]},
                reliability_score=0.95 if outage else 0.90,
                timestamp=latest.checked_at,
            )
        )
        await notification_service.notify_critical_incident(
            incident=active,
            service_name=service.name,
            db=db,
        )
