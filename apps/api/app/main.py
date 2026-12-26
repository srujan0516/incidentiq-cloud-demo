"""IncidentIQ API — Application Entry Point.

This module creates and configures the FastAPI application.
All routers, middleware, and lifecycle handlers are registered here.
"""

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.db.session import check_db_connection

logger = logging.getLogger(__name__)


# =============================================================================
# Application Lifespan (startup + shutdown)
# =============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle.

    Startup:
    - Verify database connectivity
    - Verify Ollama/LLM connectivity
    - Reset zombie background jobs from previous process crash
    - Load embedding model (added in Phase 6)

    Shutdown:
    - Close database connections
    - Release any held resources
    """
    # -----------------------------------------------------------------------
    # STARTUP
    # -----------------------------------------------------------------------
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.info(f"Environment: {settings.ENVIRONMENT}")

    # Verify database
    db_ok = await check_db_connection()
    if not db_ok:
        logger.error("Database connection failed on startup — check POSTGRES connection settings")
    else:
        logger.info("Database connection: OK")

    # Optional AI connectivity must not delay the first scheduled probes.
    from app.domains.monitoring.scheduler import (
        monitoring_settings,
        start_monitoring_scheduler,
        stop_monitoring_scheduler,
    )

    if monitoring_settings.scheduler_enabled:
        start_monitoring_scheduler()
    if settings.NOTIFICATION_WORKER_ENABLED:
        import asyncio

        from app.integrations.notifications.worker import run_worker

        delivery_worker = asyncio.create_task(run_worker())

    try:
        if not await _check_ollama_connection():
            logger.warning("Ollama unavailable. AI features will be unavailable until it starts.")
        else:
            logger.info("LLM provider (Ollama) connection: OK — model: %s", settings.OLLAMA_MODEL)
        logger.info(f"{settings.APP_NAME} startup complete")
        yield
    finally:
        logger.info(f"{settings.APP_NAME} shutting down...")
        await stop_monitoring_scheduler()
        if settings.NOTIFICATION_WORKER_ENABLED:
            delivery_worker.cancel()
            await asyncio.gather(delivery_worker, return_exceptions=True)


# =============================================================================
# FastAPI Application
# =============================================================================
app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "AI-Powered Incident Response and Root Cause Analysis Platform. "
        "Answers: What happened? Why? Has this happened before? What to do now?"
    ),
    version=settings.APP_VERSION,
    docs_url="/docs" if not settings.is_production else None,  # Disable docs in production
    redoc_url="/redoc" if not settings.is_production else None,
    openapi_url="/openapi.json" if not settings.is_production else None,
    lifespan=lifespan,
)


# =============================================================================
# Middleware
# =============================================================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Health Endpoints
# =============================================================================
@app.get(
    "/health",
    tags=["Health"],
    summary="Liveness check",
    description="Returns OK if the application process is running.",
)
async def health() -> dict:
    """Liveness probe — returns immediately without checking dependencies."""
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
    }


@app.get(
    "/health/ready",
    tags=["Health"],
    summary="Readiness check",
    description="Returns OK if the application is ready to serve requests (DB + LLM reachable).",
)
async def health_ready() -> JSONResponse:
    """Readiness probe — checks all critical dependencies."""
    db_status = "ok" if await check_db_connection() else "error"
    llm_status = "ok" if await _check_ollama_connection() else "unavailable"

    # Application is ready to serve if DB is healthy
    # LLM unavailability puts AI features in degraded mode but doesn't block basic functionality
    is_ready = db_status == "ok"

    status_code = 200 if is_ready else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if is_ready else "not_ready",
            "checks": {
                "database": db_status,
                "llm_provider": {
                    "status": llm_status,
                    "provider": settings.LLM_PROVIDER,
                    "model": settings.OLLAMA_MODEL
                    if settings.LLM_PROVIDER == "ollama"
                    else settings.OPENAI_MODEL,
                },
            },
        },
    )


# =============================================================================
# API Routers
# =============================================================================
# Routers are registered here as they are implemented in later phases.
# Keeping all router registrations in one place makes the API surface visible.

# Phase 1: Authentication & RBAC
from app.core.auth.router import router as auth_router

app.include_router(auth_router, prefix="/api/v1/auth", tags=["Authentication"])

# Phase 1: Multi-Tenancy (Orgs, Projects, Services, Repositories, Members)
from app.core.tenancy.router import router as tenancy_router

app.include_router(tenancy_router, prefix="/api/v1/tenancy", tags=["Tenancy & Resources"])
app.include_router(tenancy_router, prefix="/api/v1", tags=["Projects & Services"])


# Phase 1: GitHub App Integration & Webhooks
from app.integrations.github.router import router as github_router

app.include_router(github_router, prefix="/api/v1/integrations/github", tags=["GitHub Integration"])

# Phase 1: Ingestion Webhooks (Alertmanager, Generic)
from app.integrations.ingestion.router import router as ingestion_router

app.include_router(ingestion_router, prefix="/api/v1/webhooks", tags=["Ingestion Webhooks"])

# Phase 1: Incidents Management
from app.domains.incidents.router import router as incidents_router

app.include_router(incidents_router, prefix="/api/v1/incidents", tags=["Incidents"])

# Phase 1: Deployments Tracking
from app.domains.deployments.router import router as deployments_router

app.include_router(deployments_router, prefix="/api/v1/deployments", tags=["Deployments"])

# Phase 1: Code Changes & PR Analysis
from app.domains.changes.router import router as changes_router
from app.domains.code_health.router import router as code_health_router

app.include_router(changes_router, prefix="/api/v1/changes", tags=["Code Changes"])
app.include_router(code_health_router, prefix="/api/v1/code-health", tags=["Code health"])

# Phase 1: Security Audit Logs
from app.domains.audit.router import router as audit_router

app.include_router(audit_router, prefix="/api/v1/audit-logs", tags=["Audit Logs"])

# Phase 2: Evidence Management
from app.ai.evidence.router import router as evidence_router

app.include_router(evidence_router, prefix="/api/v1/incidents", tags=["Evidence"])

# Phase 2: Incident Root Cause Analysis (RCA) & RAG Investigation
from app.ai.rca.router import router as rca_router

app.include_router(rca_router, prefix="/api/v1/rca", tags=["RCA & Investigation"])

# Phase 2: Engineering Memory & Institutional Knowledge
from app.ai.knowledge.router import router as knowledge_router

app.include_router(knowledge_router, prefix="/api/v1/knowledge", tags=["Engineering Memory"])

# Phase 3: Synthetic Monitoring & Service Health Checks
from app.domains.monitoring.router import router as monitoring_router

app.include_router(
    monitoring_router, prefix="/api/v1/monitoring", tags=["Monitoring & Health Checks"]
)

# Phase 3: Incident Postmortem and Change Risk Reports
from app.domains.reports.router import router as reports_router

app.include_router(reports_router, prefix="/api/v1/reports", tags=["Postmortems & Reports"])

# Phase 3: Email Notifications & SMTP
from app.integrations.notifications.router import router as notifications_router

app.include_router(notifications_router, prefix="/api/v1/notifications", tags=["Notifications"])

# Logs & Evidence Ingestion
from app.domains.logs.router import router as logs_router

app.include_router(logs_router, prefix="/api/v1/logs", tags=["Application Logs"])

# Customer Problem Feedback
from app.domains.feedback.router import router as feedback_router

app.include_router(feedback_router, prefix="/api/v1/feedback", tags=["Customer Feedback"])


# =============================================================================
# Utility Functions
# =============================================================================
async def _check_ollama_connection() -> bool:
    """Check if Ollama is reachable. Used by readiness probe and lifespan."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            return response.status_code == 200
    except Exception:
        return False
