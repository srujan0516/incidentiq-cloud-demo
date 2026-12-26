"""Run with python -m app.domains.monitoring.worker apart from the API process."""

import asyncio
import logging
import signal

from app.core.db.session import async_engine
from app.core.worker_health import worker_health
from app.domains.monitoring.scheduler import start_monitoring_scheduler, stop_monitoring_scheduler


async def main() -> None:
    loop = asyncio.get_running_loop()
    main_task = asyncio.current_task()
    if main_task is None:
        raise RuntimeError("Monitoring worker requires an active event loop task")
    try:
        loop.add_signal_handler(signal.SIGTERM, main_task.cancel)
    except NotImplementedError:  # Windows event loops support cancellation by Ctrl+C.
        pass
    try:
        async with worker_health() as health:
            await asyncio.shield(start_monitoring_scheduler(health))
    except asyncio.CancelledError:
        pass
    finally:
        await stop_monitoring_scheduler()
        await async_engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
