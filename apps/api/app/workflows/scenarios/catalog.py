"""Realistic Synthetic Incident Scenarios for Evaluation and Demonstrations."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TypedDict

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models.deployment import Deployment, DeploymentStatus
from app.core.models.evidence import Evidence
from app.core.models.incident import (
    Incident,
    IncidentEvent,
    IncidentEventType,
    IncidentSeverity,
    IncidentStatus,
)
from app.core.models.project import Project, Repository, Service
from app.core.models.pull_request import PRAnalysis, PullRequest


class _ChangedFile(TypedDict):
    filename: str
    changes: int
    additions: int
    deletions: int


class _ScenarioPullRequest(TypedDict):
    title: str
    files: list[_ChangedFile]
    commit_sha: str


class _ScenarioAlert(TypedDict):
    title: str
    description: str
    source: str


class _Scenario(TypedDict):
    id: str
    title: str
    service_name: str
    severity: str
    description: str
    pr: _ScenarioPullRequest | None
    alert: _ScenarioAlert
    expected_root_cause: str
    grounding_type: str


SYNTHETIC_SCENARIOS: list[_Scenario] = [
    {
        "id": "scenario_db_migration",
        "title": "PostgreSQL Connection Pool Exhaustion on billing-service",
        "service_name": "billing-service",
        "severity": IncidentSeverity.P1.value,
        "description": "Active connections reached 100/100 limit. Client timeouts exceeding 5000ms following DDL migration.",
        "pr": {
            "title": "Add index and foreign key column to invoice items",
            "files": [
                {"filename": "alembic/versions/004_invoice_fk.py", "changes": 45, "additions": 45, "deletions": 0},
                {"filename": "app/models/invoice.py", "changes": 20, "additions": 15, "deletions": 5},
            ],
            "commit_sha": "a1b2c3d4e5f6",
        },
        "alert": {
            "title": "PostgresConnectionPoolExhausted",
            "description": "billing-service active database connections saturated at 100/100 pool max.",
            "source": "alertmanager",
        },
        "expected_root_cause": "Database schema migration executed an exclusive lock without concurrent indexing",
        "grounding_type": "migration",
    },
    {
        "id": "scenario_auth_regression",
        "title": "Elevated 401/500 Authorization Failures on auth-service",
        "service_name": "auth-service",
        "severity": IncidentSeverity.P1.value,
        "description": "API Gateway rejecting 42% of incoming Bearer tokens with invalid signature errors.",
        "pr": {
            "title": "Upgrade JWT token verification algorithm to ES256",
            "files": [
                {"filename": "app/auth/security.py", "changes": 50, "additions": 30, "deletions": 20},
                {"filename": "config/jwt.yaml", "changes": 15, "additions": 10, "deletions": 5},
            ],
            "commit_sha": "b2c3d4e5f6a1",
        },
        "alert": {
            "title": "JWTValidationFailureRateSpike",
            "description": "auth-service token validation failure rate spiked to 42.1%.",
            "source": "alertmanager",
        },
        "expected_root_cause": "Recent release introduced regression in request handler",
        "grounding_type": "auth",
    },
    {
        "id": "scenario_api_5xx_deployment",
        "title": "Elevated 5xx Error Rate on checkout API",
        "service_name": "checkout-service",
        "severity": IncidentSeverity.P2.value,
        "description": "HTTP 500 spike on POST /v1/checkout following release e4a1b02.",
        "pr": {
            "title": "Add promo code discount calculation to cart",
            "files": [
                {"filename": "app/checkout/router.py", "changes": 40, "additions": 35, "deletions": 5},
                {"filename": "app/checkout/service.py", "changes": 85, "additions": 70, "deletions": 15},
            ],
            "commit_sha": "e4a1b0289f11",
        },
        "alert": {
            "title": "HTTP5xxSpike",
            "description": "5.4% error rate observed on /checkout API calls.",
            "source": "alertmanager",
        },
        "expected_root_cause": "Recent deployment introduced unhandled exception in service handler.",
        "grounding_type": "deployment",
    },
    {
        "id": "scenario_dependency_failure",
        "title": "Redis Connection Timeouts on cache-service",
        "service_name": "cache-service",
        "severity": IncidentSeverity.P2.value,
        "description": "Redis client handshake timeouts causing session cache lookup misses.",
        "pr": {
            "title": "Bump redis-py client library from 4.5 to 5.0",
            "files": [
                {"filename": "requirements.txt", "changes": 2, "additions": 1, "deletions": 1},
                {"filename": "Dockerfile", "changes": 4, "additions": 2, "deletions": 2},
            ],
            "commit_sha": "d4e5f6a1b2c3",
        },
        "alert": {
            "title": "RedisClientHandshakeTimeout",
            "description": "cache-service connection pool timeout rate exceeded 5%.",
            "source": "datadog",
        },
        "expected_root_cause": "Recent release introduced regression in request handler",
        "grounding_type": "dependency",
    },
    {
        "id": "scenario_insufficient_evidence",
        "title": "Intermittent Network Latency Spike on ingress-gateway",
        "service_name": "ingress-gateway",
        "severity": IncidentSeverity.P3.value,
        "description": "Isolated latency alert firing with zero recent deployments, zero code changes, and no error logs.",
        "pr": None,
        "alert": {
            "title": "IngressLatencyElevated",
            "description": "p99 latency reached 450ms for 3 minutes without active changes.",
            "source": "generic_webhook",
        },
        "expected_root_cause": "Insufficient evidence.",
        "grounding_type": "insufficient_evidence",
    },
]


async def seed_synthetic_scenario(
    db: AsyncSession,
    org_id: uuid.UUID,
    scenario_id: str,
    project_id: uuid.UUID | None = None,
) -> Incident:
    """Instantiate a realistic synthetic incident scenario in the database."""
    ALIASES = {
        "checkout_auth_cascade": "scenario_auth_regression",
        "database_pool_exhaustion": "scenario_db_migration",
        "memory_leak": "scenario_dependency_failure",
        "api_5xx": "scenario_api_5xx_deployment",
        "latency_spike": "scenario_insufficient_evidence",
    }
    target_id = ALIASES.get(scenario_id, scenario_id)
    scenario = next((s for s in SYNTHETIC_SCENARIOS if s["id"] == target_id or s["id"] == scenario_id), None)
    if not scenario:
        scenario = SYNTHETIC_SCENARIOS[0]

    # 1. Ensure project and service exist
    from sqlalchemy import select
    project = None
    if project_id:
        res_p = await db.execute(select(Project).where(Project.id == project_id, Project.org_id == org_id))
        project = res_p.scalars().first()

    if not project:
        proj_slug = f"project-{scenario['service_name']}"
        res = await db.execute(select(Project).where(Project.org_id == org_id, Project.slug == proj_slug))
        project = res.scalars().first()
        if not project:
            project = Project(org_id=org_id, name="Platform Services", slug=proj_slug)
            db.add(project)
            await db.flush()

    res_svc = await db.execute(select(Service).where(Service.org_id == org_id, Service.slug == scenario["service_name"]))
    service = res_svc.scalars().first()
    if not service:
        service = Service(
            org_id=org_id,
            project_id=project.id,
            name=scenario["service_name"],
            slug=scenario["service_name"],
        )
        db.add(service)
        await db.flush()

    res_repo = await db.execute(select(Repository).where(Repository.org_id == org_id, Repository.name == scenario["service_name"]))
    repo = res_repo.scalars().first()
    if not repo:
        repo = Repository(
            org_id=org_id,
            project_id=project.id,
            github_repo_id=abs(hash(scenario["service_name"])) % 1000000 + 10000,
            name=scenario["service_name"],
            full_name=f"acme/{scenario['service_name']}",
            default_branch="main",
        )
        db.add(repo)
        await db.flush()

    now = datetime.now(UTC)

    # 2. Add PR and Deployment if scenario includes them
    pr_record = None
    deploy_record = None
    pr_data = scenario["pr"]
    if pr_data:
        from sqlalchemy import func, select

        max_pr_stmt = select(func.max(PullRequest.pr_number)).where(PullRequest.repository_id == repo.id)
        max_pr = (await db.execute(max_pr_stmt)).scalar() or 100
        pr_number = max_pr + 1

        pr_record = PullRequest(
            org_id=org_id,
            repository_id=repo.id,
            pr_number=pr_number,
            title=pr_data["title"],
            author="alex-dev",
            state="merged",
            head_sha=pr_data["commit_sha"],
            base_sha="0000000",
            head_branch="feature/enhancement",
            base_branch="main",
            merged_at=now - timedelta(minutes=18),
        )
        db.add(pr_record)
        await db.flush()

        from app.ai.risk.blast_radius import BlastRadiusAnalyzer
        from app.ai.risk.engine import DeterministicRiskEngine

        files = [dict(change) for change in pr_data["files"]]
        level, score, summary, rules = DeterministicRiskEngine().evaluate(files, service_name=service.name)
        blast = BlastRadiusAnalyzer().analyze(files, service_name=service.name)

        analysis = PRAnalysis(
            org_id=org_id,
            pull_request_id=pr_record.id,
            commit_sha=pr_data["commit_sha"],
            risk_level=level,
            risk_score=score,
            summary=summary,
            risk_factors=rules,
            blast_radius=blast,
            feedback_status="sent",
            completed_at=now - timedelta(minutes=17),
        )
        db.add(analysis)

        deploy_record = Deployment(
            org_id=org_id,
            service_id=service.id,
            repository_id=repo.id,
            environment="production",
            commit_sha=pr_data["commit_sha"],
            branch="main",
            status=DeploymentStatus.SUCCESS.value,
            deployed_by="ci/cd-pipeline",
            deployment_time=now - timedelta(minutes=15),
        )
        db.add(deploy_record)
        await db.flush()

    # 3. Create Incident
    incident = Incident(
        org_id=org_id,
        project_id=project.id,
        service_id=service.id,
        title=scenario["title"],
        description=scenario["description"],
        severity=scenario["severity"],
        status=IncidentStatus.TRIGGERED.value,
        source=scenario["alert"]["source"],
        created_at=now,
    )
    db.add(incident)
    await db.flush()

    # 4. Create timeline event & normalized alert evidence
    event = IncidentEvent(
        incident_id=incident.id,
        event_type=IncidentEventType.ALERT.value,
        source=scenario["alert"]["source"],
        title=scenario["alert"]["title"],
        description=scenario["alert"]["description"],
        timestamp=now,
    )
    db.add(event)

    ev = Evidence(
        org_id=org_id,
        incident_id=incident.id,
        service_id=service.id,
        evidence_type="alert",
        source=scenario["alert"]["source"],
        title=scenario["alert"]["title"],
        content=f"Alert: {scenario['alert']['title']}\nDetails: {scenario['alert']['description']}",
        reliability_score=0.90,
        timestamp=now,
    )
    db.add(ev)

    await db.commit()
    await db.refresh(incident)
    return incident
