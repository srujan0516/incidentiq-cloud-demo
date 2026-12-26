"""Process the transactional mail outbox independently of API and probe work."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.config import settings
from app.core.db.session import AsyncSessionLocal, async_engine
from app.core.models.notification import NotificationDelivery as Delivery
from app.core.worker_health import WorkerHealth, worker_health
from app.integrations.notifications.base import NotificationMessage
from app.integrations.notifications.service import notification_service

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 6


async def dispatch_one(session_factory=AsyncSessionLocal, service=notification_service) -> bool:
    """Fence expired claims. SMTP can accept mail before a crash, so delivery is at least once."""
    now = datetime.now(UTC)
    token = uuid.uuid4()
    async with session_factory() as db, db.begin():
        delivery = await db.scalar(
            select(Delivery)
            .where(Delivery.state.in_(["queued", "retry", "sending"]), Delivery.available_at <= now)
            .order_by(Delivery.available_at, Delivery.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if delivery is None:
            return False
        if delivery.attempts >= MAX_ATTEMPTS:
            delivery.state = "failed"
            delivery.lease_token = None
            return True
        if not settings.NOTIFICATION_ENABLED or service.email_adapter.dry_run:
            delivery.state = "disabled" if not settings.NOTIFICATION_ENABLED else "dry_run"
            delivery.lease_token = None
            return True
        allowed = await service.get_project_recipients(db, delivery.project_id, delivery.event_type)
        if delivery.recipient not in allowed:
            delivery.state = "cancelled"
            delivery.lease_token = None
            return True
        delivery.state = "sending"
        delivery.lease_token = token
        delivery.available_at = now + timedelta(minutes=2)
        delivery.attempts += 1
        attempt, key = delivery.attempts, delivery.id
        message = NotificationMessage(
            title=delivery.subject,
            body=delivery.body,
            severity=delivery.severity,
            target_channel=delivery.recipient,
            metadata={"delivery_id": str(key)},
        )
    try:
        accepted = await service.email_adapter.send(message)
    except Exception:
        logger.exception("Delivery %s failed on attempt %d", key, attempt)
        accepted = False

    state = "accepted" if accepted else ("failed" if attempt >= MAX_ATTEMPTS else "retry")
    due = datetime.now(UTC) + timedelta(seconds=min(900, 10 * 2 ** (attempt - 1)))
    async with session_factory() as db, db.begin():
        await db.execute(
            update(Delivery)
            .where(Delivery.id == key, Delivery.lease_token == token)
            .values(state=state, lease_token=None, available_at=due)
        )
    return True


async def run_worker(health: WorkerHealth | None = None) -> None:
    while True:
        try:
            processed = await dispatch_one()
            if health is not None:
                health.progress()
            if not processed:
                await asyncio.sleep(2)
        except Exception:
            logger.exception("Delivery worker unavailable")
            await asyncio.sleep(5)


async def main() -> None:
    try:
        async with worker_health() as health:
            await run_worker(health)
    finally:
        await async_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
