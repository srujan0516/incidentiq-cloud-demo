"""Scoped monitoring telemetry, configuration and manual diagnostics."""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy import Integer, and_, case, cast, extract, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import get_current_org, require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.incident import Incident
from app.core.models.monitoring import MonitorSchedule, ServiceHealthCheck
from app.core.models.organization import Organization, OrganizationMember, Role
from app.core.models.project import Project, Service
from app.core.tenancy.schemas import MonitorInput, ServiceResponse
from app.domains.monitoring.coverage import summarize_slots
from app.domains.monitoring.prober import (
    HIGH_LATENCY_THRESHOLD_MS,
    PROBE_TIMEOUT_SECONDS,
    SyntheticProber,
    as_utc,
    interval_seconds,
    same_streak,
)

router = APIRouter()
Db = Annotated[AsyncSession, Depends(get_db)]
Org = Annotated[Organization, Depends(get_current_org)]
Scope = Annotated[Project, Depends(require_current_project)]
Engineer = Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))]
TREND_LENGTH = 20
WINDOW = timedelta(hours=24)
HealthStatus = Literal[
    "HEALTHY", "DEGRADED", "DOWN", "UNKNOWN", "STALE", "PAUSED", "NOT_CONFIGURED"
]


class TrendSample(BaseModel):
    status_code: int | None
    latency_ms: float
    is_healthy: bool
    error_message: str | None
    checked_at: datetime


class ServiceHealthCheckResponse(TrendSample):
    id: uuid.UUID
    service_id: uuid.UUID
    source: str
    scheduled_for: datetime | None
    config_updated_at: datetime | None = None


class ServiceMonitoringStatusResponse(BaseModel):
    id: uuid.UUID
    service_id: uuid.UUID
    name: str
    slug: str
    tier: str
    health_check_url: str | None
    check_interval_seconds: int
    status: HealthStatus
    latest_latency_ms: float | None
    latest_status_code: int | None
    last_checked_at: datetime | None
    next_check_at: datetime | None
    config_updated_at: datetime
    uptime_percentage: float | None
    uptime_window_hours: int = 24
    checks_24h: int
    failures_24h: int
    p95_latency_ms_24h: float | None
    coverage_percentage: float | None
    consecutive_failures: int
    trend: list[TrendSample]


class MonitoringConfigUpdateRequest(MonitorInput):
    health_check_url: str | None = Field(default=None, max_length=500)
    check_interval_seconds: int = Field(default=30, ge=5, le=86400)


def _scope(org: Organization, project: Project):
    return [Service.org_id == org.id, Service.project_id == project.id]


async def _service(db: Db, org: Org, project: Scope, service_id: uuid.UUID) -> Service:
    service = await db.scalar(
        select(Service).where(*_scope(org, project), Service.id == service_id)
    )
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    return service


def _recorded_slot(now: datetime, postgres: bool):
    """Match only due slots on the exact cadence of the current service revision."""
    check = ServiceHealthCheck
    slot, revision = check.scheduled_for, Service.updated_at
    seconds = Service.check_interval_seconds
    step = case(
        (seconds == 0, 30),
        (seconds < 5, 5),
        (seconds > 86400, 86400),
        else_=func.coalesce(seconds, 30),
    )
    if postgres:
        # PostgreSQL EXTRACT returns numeric, preserving sub-second revisions.
        aligned = extract("epoch", slot - revision) % step == 0
    else:
        # SQLite stores SQLAlchemy datetimes as text. Avoid rounding via julianday.
        elapsed = cast(func.strftime("%s", slot), Integer) - cast(
            func.strftime("%s", revision), Integer
        )
        aligned = and_(elapsed % step == 0, func.substr(slot, 20) == func.substr(revision, 20))
    return and_(
        check.config_updated_at == revision,
        slot >= revision,
        slot > now - WINDOW,
        slot <= now,
        aligned,
    )


def _telemetry_queries(scope: list, now: datetime, postgres: bool):
    """Two bulk reads. PostgreSQL can seek directly to the newest rows per service."""
    check = ServiceHealthCheck
    match = (
        check.service_id == Service.id,
        check.org_id == Service.org_id,
        check.source == "scheduled",
        or_(check.config_updated_at == Service.updated_at, check.config_updated_at.is_(None)),
        check.checked_at <= now,
    )
    fields = (
        check.service_id,
        check.checked_at,
        check.scheduled_for,
        check.is_healthy,
        check.latency_ms,
        check.status_code,
        check.error_message,
    )
    order = check.checked_at.desc()
    slot = _recorded_slot(now, postgres)
    if postgres:
        latest = (
            select(*fields)
            .where(*match)
            .order_by(order)
            .limit(TREND_LENGTH)
            .correlate(Service)
            .lateral()
        )
        recent = (
            select(latest)
            .select_from(Service)
            .join(latest, true())
            .where(*scope)
            .order_by(latest.c.checked_at.desc())
        )
        stats = (
            select(
                check.service_id,
                func.count(),
                func.count().filter(check.is_healthy.is_(False)),
                func.percentile_disc(0.95).within_group(check.latency_ms),
                func.count().filter(slot),
            )
            .select_from(Service)
            .join(check)
            .where(*scope, *match, check.checked_at > now - WINDOW)
            .group_by(check.service_id)
        )
    else:
        # SQLite test databases lack LATERAL and percentile_disc.
        ranked = (
            select(
                *fields,
                func.row_number().over(partition_by=check.service_id, order_by=order).label("rn"),
            )
            .select_from(Service)
            .join(check)
            .where(*scope, *match)
            .subquery()
        )
        recent = (
            select(ranked).where(ranked.c.rn <= TREND_LENGTH).order_by(ranked.c.checked_at.desc())
        )
        window = (
            select(
                check.service_id,
                check.is_healthy,
                check.latency_ms,
                case((slot, 1), else_=0).label("recorded"),
                func.count().over(partition_by=check.service_id).label("total"),
                func.row_number()
                .over(partition_by=check.service_id, order_by=check.latency_ms)
                .label("rk"),
            )
            .select_from(Service)
            .join(check)
            .where(*scope, *match, check.checked_at > now - WINDOW)
            .subquery()
        ).c
        stats = select(
            window.service_id,
            func.count(),
            func.count().filter(window.is_healthy.is_(False)),
            func.min(case((window.rk * 100 >= window.total * 95, window.latency_ms))),
            func.sum(window.recorded),
        ).group_by(window.service_id)
    return recent, stats


def _health(service: Service, latest: TrendSample | None, now: datetime) -> HealthStatus:
    if not service.is_active:
        return "PAUSED"
    if not service.health_check_url:
        return "NOT_CONFIGURED"
    if not latest:
        return "UNKNOWN"
    if (now - latest.checked_at).total_seconds() > interval_seconds(
        service
    ) * 2 + PROBE_TIMEOUT_SECONDS:
        return "STALE"
    if not latest.is_healthy:
        return "DOWN"
    if latest.latency_ms >= HIGH_LATENCY_THRESHOLD_MS:
        return "DEGRADED"
    return "HEALTHY"


class CatalogItem(ServiceResponse):
    status: str
    last_checked_at: datetime | None
    open_incident_id: uuid.UUID | None


class CatalogPage(BaseModel):
    total: int
    items: list[CatalogItem]


@router.get("/catalog", response_model=CatalogPage)
async def service_catalog(
    current_org: Org,
    db: Db,
    current_project: Scope,
    search: Annotated[str, Query(max_length=255)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Share identical, authorized catalog requests only while the query is running."""
    term = search.strip()

    async def load() -> bytes:
        page = await _load_catalog(current_org, db, current_project, term, limit, offset)
        return page.model_dump_json().encode()

    return await _shared_read(
        db, ("catalog", current_org.id, current_project.id, term, limit, offset), load
    )


async def _load_catalog(
    current_org: Organization,
    db: AsyncSession,
    current_project: Project,
    search: str,
    limit: int,
    offset: int,
) -> CatalogPage:
    """Paginate before loading the newest observation and open incident per service."""
    now = datetime.now(UTC)
    scope = _scope(current_org, current_project)
    if search:
        scope.append(
            or_(
                *[
                    field.icontains(search, autoescape=True)
                    for field in (Service.name, Service.slug, Service.health_check_url)
                ]
            )
        )
    page = (
        select(Service.id, func.count().over().label("total"))
        .where(*scope)
        .order_by(Service.name, Service.id)
        .offset(offset)
        .limit(limit)
        .subquery()
    )
    check = ServiceHealthCheck
    latest = (
        select(check.id)
        .where(
            check.service_id == Service.id,
            check.org_id == current_org.id,
            check.source == "scheduled",
            check.checked_at <= now,
            or_(check.config_updated_at == Service.updated_at, check.config_updated_at.is_(None)),
        )
        .order_by(check.checked_at.desc(), check.id.desc())
        .limit(1)
        .correlate(Service)
        .scalar_subquery()
    )
    active = (
        select(Incident.id)
        .where(
            Incident.org_id == current_org.id,
            Incident.project_id == current_project.id,
            Incident.service_id == Service.id,
            Incident.status != "resolved",
        )
        .order_by(Incident.created_at.desc(), Incident.id.desc())
        .limit(1)
        .correlate(Service)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(Service, check, active, page.c.total)
        .select_from(Service)
        .join(page, page.c.id == Service.id)
        .outerjoin(check, check.id == latest)
        .order_by(Service.name, Service.id)
    )
    total = 0
    items = []
    for service, observation, incident_id, matching_services in rows:
        total = matching_services
        sample = (
            TrendSample.model_validate(observation, from_attributes=True) if observation else None
        )
        if sample:
            sample.checked_at = as_utc(sample.checked_at)
        items.append(
            CatalogItem(
                **ServiceResponse.model_validate(service, from_attributes=True).model_dump(),
                status=_health(service, sample, now),
                last_checked_at=sample.checked_at if sample else None,
                open_incident_id=incident_id,
            )
        )
    if not items and offset:
        total = (await db.execute(select(func.count(Service.id)).where(*scope))).scalar_one()
    return CatalogPage(total=total, items=items)


_fleet_adapter = TypeAdapter(list[ServiceMonitoringStatusResponse])
_readers: dict[tuple, asyncio.Future[bytes | None]] = {}


@router.get("/services", response_model=list[ServiceMonitoringStatusResponse])
async def monitor_inventory(
    current_org: Org,
    db: Db,
    current_project: Scope,
    limit: Annotated[int | None, Query(ge=1, le=250)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Share overlapping reads only after each caller passes the access checks.

    No completed response is cached. A later poll always gets a fresh observation.
    The unpaged form remains available for the project-wide overview.
    """

    async def load() -> bytes:
        data = await list_monitored_services(current_org, db, current_project, limit, offset)
        return _fleet_adapter.dump_json(data)

    return await _shared_read(
        db, ("inventory", current_org.id, current_project.id, limit, offset), load
    )


async def _shared_read(
    db: AsyncSession, scope: tuple, load: Callable[[], Awaitable[bytes]]
) -> Response:
    """Fan out one in-flight response. Never retain it across polls."""
    loop = asyncio.get_running_loop()
    key = (loop, db.get_bind(), *scope)
    headers = {"Cache-Control": "private, no-store"}
    while (pending := _readers.get(key)) is not None:
        # Don't occupy a PostgreSQL connection while waiting on another reader.
        if db.get_bind().dialect.name == "postgresql":
            await db.commit()
        body = await asyncio.shield(pending)
        if body is not None:
            return Response(body, media_type="application/json", headers=headers)
        # A failed or cancelled reader releases the next waiter to try again.
    future = loop.create_future()
    _readers[key] = future
    try:
        body = await load()
        future.set_result(body)
        return Response(body, media_type="application/json", headers=headers)
    finally:
        _readers.pop(key, None)
        if not future.done():
            future.set_result(None)


async def list_monitored_services(
    current_org: Org, db: Db, current_project: Scope, limit: int | None = None, offset: int = 0
):
    """Observed success and coverage of expected scheduled checks for the current configuration."""
    now = datetime.now(UTC)
    scope = _scope(current_org, current_project)
    services = (
        await db.execute(
            select(Service, MonitorSchedule)
            .outerjoin(MonitorSchedule)
            .where(*scope)
            .order_by(Service.name, Service.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    if not services:
        return []
    if limit is not None or offset:
        scope.append(Service.id.in_([service.id for service, _ in services]))
    recent_query, stats_query = _telemetry_queries(
        scope, now, db.get_bind().dialect.name == "postgresql"
    )
    trends: dict[uuid.UUID, list[TrendSample]] = defaultdict(list)
    slots: dict[uuid.UUID, list[datetime]] = defaultdict(list)
    for row in await db.execute(recent_query):
        slots[row.service_id].append(row.scheduled_for or row.checked_at)
        trends[row.service_id].append(
            TrendSample(
                checked_at=as_utc(row.checked_at),
                latency_ms=row.latency_ms,
                status_code=row.status_code,
                is_healthy=row.is_healthy,
                error_message=row.error_message,
            )
        )
    stats = {sid: values for sid, *values in await db.execute(stats_query)}
    results = []
    for service, cursor in services:
        trend = trends[service.id]
        latest = trend[0] if trend else None
        count, failed, p95, recorded = stats.get(service.id, (0, 0, None, 0))
        interval = interval_seconds(service)
        bad_streak = 0
        newer = None
        for sample, slot in zip(trend, slots[service.id], strict=True):
            if sample.is_healthy or (newer is not None and not same_streak(newer, slot, interval)):
                break
            bad_streak += 1
            newer = slot
        revision = as_utc(service.updated_at)
        next_check = None
        coverage = None
        if service.is_active and service.health_check_url:
            if cursor and as_utc(cursor.config_updated_at) == revision:
                next_check = as_utc(cursor.next_check_at)
            # Slots begin at revision + n * interval. Exclude the left boundary
            # of the rolling window, including when the cadence does not divide 24h.
            step = timedelta(seconds=interval)
            last_slot = (now - revision) // step
            first_slot = max(0, (now - WINDOW - revision) // step + 1)
            expected = last_slot - first_slot + 1
            if expected > 0:
                coverage = round(recorded * 100 / expected, 2)
        results.append(
            ServiceMonitoringStatusResponse(
                id=service.id,
                service_id=service.id,
                name=service.name,
                slug=service.slug,
                tier=service.tier,
                health_check_url=service.health_check_url,
                check_interval_seconds=interval,
                status=_health(service, latest, now),
                latest_latency_ms=latest.latency_ms if latest else None,
                latest_status_code=latest.status_code if latest else None,
                last_checked_at=latest.checked_at if latest else None,
                next_check_at=next_check,
                config_updated_at=revision,
                uptime_percentage=round((count - failed) * 100 / count, 3) if count else None,
                checks_24h=count,
                failures_24h=failed,
                p95_latency_ms_24h=p95,
                coverage_percentage=coverage,
                consecutive_failures=bad_streak,
                trend=trend[::-1],
            )
        )
    return results


@router.post("/services/{service_id}/probe", response_model=ServiceHealthCheckResponse)
async def probe_service_endpoint(
    service_id: uuid.UUID, current_org: Org, db: Db, _role: Engineer, current_project: Scope
):
    """Record a manual diagnostic without changing availability or incident state."""
    service = await _service(db, current_org, current_project, service_id)
    if not service.health_check_url:
        raise HTTPException(status_code=400, detail="Service has no configured health check URL")
    # Release the connection while the external HTTP request is in flight.
    await db.commit()
    return await SyntheticProber().probe_service(db=db, service=service, source="manual")


@router.get("/services/{service_id}/history", response_model=list[ServiceHealthCheckResponse])
async def get_service_health_history(
    service_id: uuid.UUID,
    current_org: Org,
    db: Db,
    current_project: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    current_config: bool = False,
):
    """All recent probes, including manual diagnostics and unclassified legacy results."""
    service = await _service(db, current_org, current_project, service_id)
    query = select(ServiceHealthCheck).where(
        ServiceHealthCheck.service_id == service_id,
        ServiceHealthCheck.org_id == current_org.id,
    )
    if current_config:
        query = query.where(ServiceHealthCheck.config_updated_at == service.updated_at)
    return (
        await db.scalars(query.order_by(ServiceHealthCheck.checked_at.desc()).limit(limit))
    ).all()


class ScheduleGap(BaseModel):
    first: datetime
    last: datetime
    count: int


class ScheduleCoverage(BaseModel):
    config_updated_at: datetime
    as_of: datetime
    expected_15m: int
    recorded_15m: int
    expected: int
    recorded: int
    pending: int
    missing: int
    gaps: list[ScheduleGap]


@router.get("/services/{service_id}/coverage", response_model=ScheduleCoverage | None)
async def get_schedule_coverage(
    service_id: uuid.UUID, current_org: Org, db: Db, current_project: Scope
):
    """Return bounded gaps for the current configuration of one active monitor."""
    service = await _service(db, current_org, current_project, service_id)
    if not service.is_active or not service.health_check_url:
        return None
    now = datetime.now(UTC)
    revision = as_utc(service.updated_at)
    interval = interval_seconds(service)
    check = ServiceHealthCheck
    # The unique (service_id, scheduled_for) index supports this range read.
    # Rows with no known slot, including manual probes, cannot fill a gap.
    slots = await db.scalars(
        select(check.scheduled_for)
        .join(Service, Service.id == check.service_id)
        .where(
            check.org_id == current_org.id,
            check.service_id == service.id,
            check.source == "scheduled",
            _recorded_slot(now, db.get_bind().dialect.name == "postgresql"),
            check.checked_at <= now,
        )
        .order_by(check.scheduled_for.desc())
        .limit(17281)
    )
    stamps = [as_utc(t) for t in slots if t is not None]
    window = timedelta(minutes=15)
    recent = summarize_slots(
        revision, now, interval, (t for t in stamps if t > now - window), window=window
    )
    return {
        "config_updated_at": revision,
        "as_of": now,
        "expected_15m": recent["expected"],
        "recorded_15m": recent["recorded"],
        **summarize_slots(revision, now, interval, stamps),
    }


@router.patch("/services/{service_id}/config")
async def update_service_monitoring_config(
    service_id: uuid.UUID,
    payload: MonitoringConfigUpdateRequest,
    current_org: Org,
    db: Db,
    _role: Engineer,
    current_project: Scope,
):
    """Change the URL or cadence. An explicit null URL disables monitoring."""
    service = await _service(db, current_org, current_project, service_id)
    if "health_check_url" in payload.model_fields_set:
        service.health_check_url = payload.health_check_url or None
    if "check_interval_seconds" in payload.model_fields_set:
        service.check_interval_seconds = payload.check_interval_seconds
    await db.commit()
    return {
        "service_id": service.id,
        "health_check_url": service.health_check_url,
        "check_interval_seconds": service.check_interval_seconds,
        "status": "updated",
    }
