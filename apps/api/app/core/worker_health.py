"""Loopback readiness for a dedicated worker, independent of API health."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from time import monotonic

from app.core.config import settings

MAX_IDLE_SECONDS = 30


class WorkerHealth:
    """A heartbeat is evidence of a completed poll, including an empty queue."""

    def __init__(self) -> None:
        self.last_progress: float | None = None

    def progress(self) -> None:
        self.last_progress = monotonic()

    def ready(self) -> bool:
        return (
            self.last_progress is not None and monotonic() - self.last_progress < MAX_IDLE_SECONDS
        )

    async def respond(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # One bounded health request. Never return URLs, errors or tenant details.
        try:
            async with asyncio.timeout(2):
                request = await reader.readuntil(b"\r\n\r\n")
                if request.split(b"\r\n", 1)[0] not in (
                    b"GET /healthz HTTP/1.1",
                    b"GET /healthz HTTP/1.0",
                ):
                    status = b"404 Not Found"
                elif self.ready():
                    status = b"204 No Content"
                else:
                    status = b"503 Service Unavailable"
                writer.write(
                    b"HTTP/1.1 "
                    + status
                    + b"\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
        except (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()


@asynccontextmanager
async def worker_health() -> AsyncIterator[WorkerHealth]:
    health = WorkerHealth()
    port = settings.WORKER_HEALTH_PORT
    if port is None:
        yield health
        return
    async with await asyncio.start_server(health.respond, "127.0.0.1", port, limit=2048):
        yield health
