"""One sleeping demo instance. Only Next.js binds to the public port."""

import asyncio
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from sqlalchemy.engine import make_url


def configure():
    url = make_url(os.environ.pop("NEON_DATABASE_URL"))
    if (
        url.drivername not in {"postgres", "postgresql"}
        or not url.host
        or not url.host.endswith(".neon.tech")
        or not url.password
        or not url.username
        or not url.database
        or "-pooler." in url.host
    ):
        raise ValueError(
            "Use a direct Neon Postgres URL with a dedicated project and database"
        )
    # Native asyncpg and libpq use different TLS parameters. Require verified
    # TLS for both, and do not pass libpq-only options into asyncpg.
    sync = url.set(
        drivername="postgresql+psycopg2",
        query={
            "sslmode": "verify-full",
            "sslrootcert": "/etc/ssl/certs/ca-certificates.crt",
        },
    )
    async_url = url.set(drivername="postgresql+asyncpg", query={"ssl": "verify-full"})
    os.environ.update(
        # asyncpg loads this path from the environment in verify-full mode.
        PGSSLROOTCERT="/etc/ssl/certs/ca-certificates.crt",
        DATABASE_URL=sync.render_as_string(hide_password=False),
        DATABASE_ASYNC_URL=async_url.render_as_string(hide_password=False),
        ENVIRONMENT="production",
        DB_POOL_SIZE="3",
        DB_MAX_OVERFLOW="2",
        MONITORING_SCHEDULER_ENABLED="true",
        MONITORING_CONCURRENCY="3",
        MONITORING_WRITE_CONCURRENCY="2",
        NOTIFICATION_WORKER_ENABLED="false",
        NOTIFICATION_DRY_RUN="true",
        GITHUB_DRY_RUN="true",
        LLM_PROVIDER="ollama",
        EMBEDDING_PROVIDER="ollama",
        OLLAMA_BASE_URL="http://127.0.0.1:11434",
    )


async def provision(password):
    from app.core.auth.router import register
    from app.core.auth.schemas import UserRegisterRequest
    from app.core.auth.security import verify_password
    from app.core.db.session import AsyncSessionLocal, async_engine
    from app.core.models.organization import User
    from sqlalchemy import select

    try:
        async with AsyncSessionLocal() as db:
            existing = (await db.scalars(select(User).limit(2))).all()
            if existing:
                if (
                    len(existing) != 1
                    or existing[0].email != "demo@incidentiq.example"
                    or not verify_password(password, existing[0].hashed_password)
                ):
                    raise RuntimeError(
                        "Expected a dedicated demo database and its original password"
                    )
                return
            await register(
                UserRegisterRequest(
                    email="demo@incidentiq.example",
                    username="demo",
                    full_name="IncidentIQ Demo",
                    org_name="Demo workspace",
                    password=password,
                ),
                db,
            )
    finally:
        await async_engine.dispose()


def api():
    import uvicorn
    from app.main import app

    # Public signup is inappropriate on a resource-limited personal demo.
    app.router.routes[:] = [
        r
        for r in app.router.routes
        if getattr(r, "path", "") != "/api/v1/auth/register"
    ]
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)


def launch():
    port = int(os.environ.get("PORT", "10000"))
    password = os.environ.pop("DEMO_PASSWORD")
    if not 16 <= len(password.encode()) <= 72 or port == 8000:
        raise ValueError("Check the generated DEMO_PASSWORD and public PORT")
    configure()
    for name in ("SECRET_KEY", "REFRESH_SECRET_KEY"):
        if len(os.environ.get(name, "")) < 32:
            raise ValueError(f"Missing generated {name}")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    asyncio.run(provision(password))
    serve(port)


def serve(port):
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    children = [
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "api"])
    ]
    try:
        deadline = time.monotonic() + 75
        while not stopping:
            if children[0].poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("API did not become ready")
            try:
                with urlopen(
                    "http://127.0.0.1:8000/health/ready", timeout=4
                ) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.5)
        if stopping:
            return
        children.append(
            subprocess.Popen(
                ["node", "--max-old-space-size=144", "server.js"],
                cwd="/web",
                env={
                    "PATH": os.environ["PATH"],
                    "NODE_ENV": "production",
                    "NEXT_TELEMETRY_DISABLED": "1",
                    "HOSTNAME": "0.0.0.0",
                    "PORT": str(port),
                    "BACKEND_INTERNAL_URL": "http://127.0.0.1:8000",
                },
            )
        )
        while not stopping:
            if any(child.poll() is not None for child in children):
                raise RuntimeError("A demo service exited unexpectedly")
            time.sleep(0.5)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["api"]:
        api()
    else:
        launch()
