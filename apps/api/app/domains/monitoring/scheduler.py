"""Fixed-cadence check scheduling with short leases shared by worker processes."""

import asyncio
import logging
import uuid
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.session import AsyncSessionLocal
from app.core.models.monitoring import MonitorSchedule
from app.core.models.project import Service
from app.core.worker_health import WorkerHealth
from app.domains.monitoring.prober import ProbeResult, SyntheticProber, as_utc, interval_seconds

logger = logging.getLogger(__name__)
# Keep coverage conservative while workers with different lease settings coexist.
LEASE_SECONDS = 20
POLL_SECONDS = 1
DRAIN_SECONDS = 8
RENEWABLE_SECONDS = 2
RENEW_PERIOD = 0.5
_scheduler_task: asyncio.Task | None = None
_scheduler_stop: asyncio.Event | None = None


class MonitoringSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_prefix="MONITORING_")
    scheduler_enabled: bool = True
    # A probe may spend five seconds on the network before waiting for a writer.
    lease_seconds: int = Field(default=LEASE_SECONDS, ge=8, le=LEASE_SECONDS)
    fast_failover: bool = False
    concurrency: int = Field(default=16, ge=1, le=64)
    write_concurrency: int = Field(default=4, ge=1, le=64)


monitoring_settings = MonitoringSettings()


@dataclass(frozen=True)
class Claim:
    service_id: uuid.UUID
    url: str
    token: uuid.UUID
    slot: datetime
    config_updated_at: datetime
    renew_until: datetime | None = None


async def _clock(db: AsyncSession) -> datetime:
    # Use one clock for shared leases. SQLite is the single-process test backend.
    if db.get_bind().dialect.name == "postgresql":
        stamp = await db.scalar(select(func.clock_timestamp()))
        if not isinstance(stamp, datetime) or stamp.tzinfo is None:
            raise RuntimeError("PostgreSQL returned an invalid lease timestamp")
        return stamp
    return datetime.now(UTC)


async def _claim_due(db: AsyncSession, limit: int) -> list[Claim]:
    """Claim at most as many slots as can begin now. Caller commits before network I/O."""
    now = await _clock(db)
    services = (
        await db.scalars(
            select(Service)
            .outerjoin(MonitorSchedule, MonitorSchedule.service_id == Service.id)
            .where(
                Service.is_active.is_(True),
                # The API's revision clock can be ahead of the lease clock.
                # Wait for slot zero instead of creating an earlier cadence.
                Service.updated_at <= now,
                Service.health_check_url.is_not(None),
                Service.health_check_url != "",
                or_(
                    MonitorSchedule.id.is_(None),
                    MonitorSchedule.config_updated_at != Service.updated_at,
                    and_(
                        MonitorSchedule.next_check_at <= now,
                        or_(
                            MonitorSchedule.lease_until.is_(None),
                            MonitorSchedule.lease_until <= now,
                        ),
                    ),
                ),
            )
            .order_by(func.coalesce(MonitorSchedule.next_check_at, Service.updated_at), Service.id)
            .limit(limit)
            .with_for_update(of=Service, skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).all()
    if not services:
        return []
    # Re-read after taking service locks. A competing worker could have committed
    # its schedule change between the original SELECT snapshot and the lock.
    cursors = {
        item.service_id: item
        for item in await db.scalars(
            select(MonitorSchedule)
            .where(MonitorSchedule.service_id.in_([s.id for s in services]))
            .execution_options(populate_existing=True)
        )
    }
    claims = []
    for service in services:
        if not service.health_check_url:
            continue
        cursor = cursors.get(service.id)
        revision = as_utc(service.updated_at)
        if cursor is None:
            cursor = MonitorSchedule(service_id=service.id)
            db.add(cursor)
        if cursor.config_updated_at is None or as_utc(cursor.config_updated_at) != revision:
            cursor.config_updated_at = revision
        elif (cursor.lease_until and as_utc(cursor.lease_until) > now) or as_utc(
            cursor.next_check_at
        ) > now:
            continue

        # A cursor determines eligibility only. Derive every slot from the
        # revision so older, off-cadence cursors self-correct on the next claim.
        step = timedelta(seconds=interval_seconds(service))
        cursor.next_check_at = revision + ((now - revision) // step) * step
        cursor.lease_token = uuid.uuid4()
        deadline = now + timedelta(seconds=monitoring_settings.lease_seconds)
        cursor.lease_until = (
            now + timedelta(seconds=RENEWABLE_SECONDS)
            if monitoring_settings.fast_failover
            else deadline
        )
        claims.append(
            Claim(
                service.id,
                service.health_check_url,
                cursor.lease_token,
                cursor.next_check_at,
                revision,
                deadline if monitoring_settings.fast_failover else None,
            )
        )
    return claims


async def _renew_claims(db: AsyncSession, claims: list[Claim]) -> int:
    """Extend only live, owned work. Lock in the same order as result writes."""
    by_token = {claim.token: claim for claim in claims if claim.renew_until is not None}
    if not by_token:
        return 0
    rows = await db.execute(
        select(Service, MonitorSchedule)
        .join(MonitorSchedule, MonitorSchedule.service_id == Service.id)
        .where(
            Service.id.in_([claim.service_id for claim in by_token.values()]),
            Service.is_active.is_(True),
            MonitorSchedule.lease_token.in_(list(by_token)),
        )
        .order_by(Service.id)
        .with_for_update(of=(Service.id, MonitorSchedule.id), skip_locked=True)
        .execution_options(populate_existing=True)
    )
    # Read the lease clock after taking locks. A delayed heartbeat must never
    # revive an expired lease, even if no successor has claimed it yet.
    now = await _clock(db)
    renewed = 0
    for service, cursor in rows:
        if cursor.lease_token is None or cursor.lease_until is None:
            continue
        claim = by_token.get(cursor.lease_token)
        if (
            claim is None
            or claim.renew_until is None
            or claim.service_id != service.id
            or as_utc(service.updated_at) != claim.config_updated_at
            or as_utc(cursor.config_updated_at) != claim.config_updated_at
            or as_utc(cursor.next_check_at) != claim.slot
            or as_utc(cursor.lease_until) <= now
        ):
            continue
        until = min(now + timedelta(seconds=RENEWABLE_SECONDS), claim.renew_until)
        if until > as_utc(cursor.lease_until):
            cursor.lease_until = until
            renewed += 1
    return renewed


async def _renew_loop(owned: dict[asyncio.Task, Claim]) -> None:
    """Use one short transaction per worker tick, independent of probe count."""
    while True:
        await asyncio.sleep(RENEW_PERIOD)
        active = [claim for task, claim in owned.items() if not task.done()]
        if not active:
            continue
        try:
            async with AsyncSessionLocal.begin() as db:
                await _renew_claims(db, active)
        except Exception as exc:
            # A disconnected worker loses ownership. Completion still checks
            # the original token, expiry, configuration and scheduled time.
            logger.warning("Probe lease renewal failed (%s)", type(exc).__name__)


async def _complete(db: AsyncSession, claim: Claim, result: ProbeResult) -> bool:
    """Fence stale completions after a pause, edit, crash or lease takeover."""
    locked = await db.execute(
        select(Service, MonitorSchedule)
        .join(MonitorSchedule, MonitorSchedule.service_id == Service.id)
        .where(Service.id == claim.service_id)
        .with_for_update(of=(Service.id, MonitorSchedule.id))
        .execution_options(populate_existing=True)
    )
    pair = locked.one_or_none()
    if pair is None:
        return False
    service, cursor = pair
    if (
        not service.is_active
        or as_utc(service.updated_at) != claim.config_updated_at
        or as_utc(cursor.config_updated_at) != claim.config_updated_at
        or as_utc(cursor.next_check_at) != claim.slot
        or cursor.lease_token != claim.token
        or not cursor.lease_until
        or as_utc(cursor.lease_until) <= await _clock(db)
    ):
        return False
    await SyntheticProber().record_result(db, service, result, scheduled_for=claim.slot)
    cursor.next_check_at = claim.slot + timedelta(seconds=interval_seconds(service))
    cursor.lease_token = None
    cursor.lease_until = None
    return True


async def _run_claim(claim: Claim, writers: AbstractAsyncContextManager | None = None) -> bool:
    """Return success only after the result and cursor have committed together."""
    try:
        result = await SyntheticProber().probe_url(claim.url)
        # A burst of fast HTTP responses must not create a connection per probe.
        # Always recheck the lease after waiting for a writer.
        async with writers or nullcontext(), AsyncSessionLocal.begin() as db:
            accepted = await _complete(db, claim, result)
        if not accepted:
            logger.info("Dropped superseded result for service %s", claim.service_id)
        return accepted
    except Exception as exc:
        # One failure rolls back only this service. The lease expires automatically.
        logger.error("Probe write failed for service %s (%s)", claim.service_id, type(exc).__name__)
        return False


async def run_monitoring_loop(
    stop: asyncio.Event | None = None, health: WorkerHealth | None = None
) -> None:
    """Refill free slots as tasks finish. Never wait on one slow batch to begin the next."""
    stop = stop or asyncio.Event()
    stopping = asyncio.create_task(stop.wait())
    pending: set[asyncio.Task] = set()
    capacity = monitoring_settings.concurrency
    write_capacity = min(capacity, monitoring_settings.write_concurrency)
    writers = asyncio.Semaphore(write_capacity)
    writing = 0
    progress = asyncio.Event()
    owned: dict[asyncio.Task, Claim] = {}
    renewer = asyncio.create_task(_renew_loop(owned)) if monitoring_settings.fast_failover else None
    idle_poll = 0.25 if renewer is not None else POLL_SECONDS

    def wake(_task):
        owned.pop(_task, None)
        progress.set()

    stopping.add_done_callback(wake)

    @asynccontextmanager
    async def write_slot():
        nonlocal writing
        # Release an HTTP slot as soon as its response arrives, even while
        # waiting for a database writer. The total lease cap limits buffering.
        writing += 1
        progress.set()
        try:
            async with writers:
                yield
        finally:
            writing -= 1

    try:
        while not stop.is_set():
            progress.clear()
            pending = {task for task in pending if not task.done()}
            probing = len(pending) - writing
            available = min(capacity - probing, capacity + write_capacity - len(pending))
            if available <= 0:
                await progress.wait()
                continue
            try:
                async with AsyncSessionLocal.begin() as db:
                    claims = await _claim_due(db, available)
                if health is not None:
                    health.progress()
                for claim in claims:
                    task = asyncio.create_task(_run_claim(claim, write_slot()))
                    pending.add(task)
                    if renewer is not None:
                        owned[task] = claim
                    task.add_done_callback(wake)
                if len(claims) == available:
                    continue
            except Exception as exc:
                logger.error("Probe scheduling failed (%s)", type(exc).__name__)
            await asyncio.wait({stopping}, timeout=idle_poll)
        # A stop may arrive while a claim is committing. Finish all owned
        # probes before exiting, without starting another claim transaction.
        if pending:
            await asyncio.wait(pending)
    finally:
        pending.add(stopping)
        if renewer is not None:
            pending.add(renewer)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


def start_monitoring_scheduler(health: WorkerHealth | None = None) -> asyncio.Task:
    global _scheduler_task, _scheduler_stop
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_stop = asyncio.Event()
        _scheduler_task = asyncio.create_task(run_monitoring_loop(_scheduler_stop, health))
    return _scheduler_task


async def stop_monitoring_scheduler() -> None:
    global _scheduler_task, _scheduler_stop
    task = _scheduler_task
    if task is None or _scheduler_stop is None:
        return
    _scheduler_stop.set()
    try:
        _, unfinished = await asyncio.wait({task}, timeout=DRAIN_SECONDS)
        if unfinished:
            logger.warning("Monitoring shutdown timed out. Unfinished leases will expire.")
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if _scheduler_task is task:
            _scheduler_task = _scheduler_stop = None
